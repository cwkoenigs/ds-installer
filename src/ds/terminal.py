"""Full-screen terminal with a transcript above a bottom-anchored command composer."""

from __future__ import annotations

import asyncio
import io
import os
from collections.abc import Awaitable, Callable
from pathlib import Path

from canon_lib import ui_style as ui
from prompt_toolkit.application import Application, get_app, get_app_or_none
from prompt_toolkit.data_structures import Point
from prompt_toolkit.document import Document
from prompt_toolkit.filters import Condition
from prompt_toolkit.formatted_text import ANSI, FormattedText, to_formatted_text
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.layout import HSplit, Layout, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.layout.dimension import Dimension
from prompt_toolkit.layout.processors import AfterInput, ConditionalProcessor
from prompt_toolkit.output import ColorDepth
from prompt_toolkit.styles import Style
from prompt_toolkit.widgets import TextArea
from rich.cells import cell_len, set_cell_size

from ds import core

Option = tuple[str, str, str]  # value, label, explanation
SHORTCUTS = [
    ("/", "Browse commands or type a name to search"),
    ("Up / Down", "Move through choices or recall a command"),
    ("PgUp / PgDn", "Scroll previous output"),
    ("Tab", "Fill in the highlighted command"),
    ("Enter", "Open a menu or select an action"),
    ("Esc", "Go back one level"),
    ("Ctrl-C", "Clear the current entry"),
    ("Ctrl-D", "Exit ds"),
]


def width() -> int:
    """Available cells on the current terminal, including after resize."""
    return get_app().output.get_size().columns


def clip(text: str, size: int) -> str:
    """Keep a label on one line, even with wide characters, line breaks or narrow windows."""
    text = " ".join(text.splitlines())
    if cell_len(text) <= size:
        return text
    if size < 4:
        return set_cell_size(text, max(size, 0))
    return set_cell_size(text, size - 3).rstrip() + "..."


def window(content: Callable[[], FormattedText], height: int | None = None) -> Window:
    """An inline block sized to its current content."""
    return Window(FormattedTextControl(content), height=height, dont_extend_height=True, wrap_lines=False)


def editor(initial: str, placeholder: str) -> TextArea:
    """An editable command line with a hint that is never part of the input."""
    area = TextArea(
        text=initial,
        multiline=False,
        wrap_lines=False,
        height=1,
        prompt=[("class:prompt", ui.G.prompt + " ")],
        style="class:composer",
    )
    area.buffer.cursor_position = len(initial)
    hint = AfterInput([("bold" if placeholder.startswith("Next: ") else "class:muted", placeholder)])
    area.control.input_processors.append(ConditionalProcessor(hint, filter=Condition(lambda: not area.text)))
    return area


def theme() -> Style:
    """Color roles for the wide composer, active row and status line, with high-contrast fallbacks."""
    roles = ui.pt_style()
    if ui.truecolor() and ui.is_dark() and "NO_COLOR" not in os.environ:
        # Sampled from the reference VS Code terminal, not the 80-column form palette.
        roles.update(
            {
                "palette-focus": "bg:#63a8f8 #191a1b",
                "composer": "bg:#343536",
                "prompt": "bold",
                "status": roles["warn"],
                "directory": roles["ok"],
            }
        )
    else:
        roles.update(
            {
                "palette-focus": "reverse",
                "composer": roles["bottom-toolbar"].split()[0] if ui.truecolor() else "",
                "status": roles["warn"],
                "directory": roles["ok"],
            }
        )
    return Style.from_dict(roles)


def directory() -> str:
    """Compact, redacted working directory for the header and footer."""
    path = Path.cwd()
    home = Path.home()
    return core.redact(str(Path("~") / path.relative_to(home)) if path.is_relative_to(home) else str(path))


def identity(tag: str, version: str) -> FormattedText:
    """Keep the product and working directory at the top, independent of menu height."""
    path = directory()
    size = width() - 4
    if cell_len(path) > size:
        # Keep the project name visible on a small terminal or a deep checkout.
        path = ".../" + path.rsplit("/", 1)[-1]
    return FormattedText(
        [
            ("bold", "\n  " + tag),
            ("class:dim", f" (v{version})\n  "),
            ("class:muted", clip(path, size)),
        ]
    )


class Screen(Application):
    """Keep a single alternate screen active while menus, inputs and confirmations change."""

    def __init__(self, tag: str) -> None:
        """The active panel owns the keys; the transcript survives every panel transition."""
        self.tag = tag
        self.origin = Path.cwd()
        self.project = ""
        self.handoff: tuple[str, Path] | None = None
        self.suggestion: tuple[str, str] | None = None
        self.version = core.version()
        self.transcript = io.StringIO()
        self.answer: asyncio.Future | None = None
        depth = (
            ColorDepth.DEPTH_1_BIT if "NO_COLOR" in os.environ else ColorDepth.DEPTH_24_BIT if ui.truecolor() else None
        )
        super().__init__(layout=Layout(Window()), full_screen=True, style=theme(), color_depth=depth)
        self.ttimeoutlen = 0.1
        self.timeoutlen = 0.2

    async def panel(self, rows: list, keys: KeyBindings, focus: TextArea | None) -> str | None:
        """Give the interaction its natural height and allocate all remaining space to prior output."""
        text = self.transcript.getvalue()
        if len(text) > 200_000:
            text = text[-160_000:].partition("\n")[2]
            self.transcript.seek(0)
            self.transcript.truncate()
            self.transcript.write(text)
        lines = text.count("\n")
        position = lines

        @keys.add("pageup")
        @keys.add("pagedown")
        def page(event: KeyPressEvent) -> None:
            nonlocal position
            direction = -1 if event.key_sequence[0].key == "pageup" else 1
            position = max(0, min(lines, position + direction * max(1, self.output.get_size().rows // 2)))

        content = FormattedTextControl(
            to_formatted_text(ANSI(text)), show_cursor=False, get_cursor_position=lambda: Point(x=0, y=position)
        )
        transcript = Window(content, height=Dimension(preferred=0), wrap_lines=True)
        header = Window(
            FormattedTextControl(lambda: identity(self.tag, self.version)),
            height=lambda: 4 if self.output.get_size().rows >= 20 else 3 if self.output.get_size().rows >= 12 else 0,
        )
        self.layout = Layout(HSplit([header, transcript, *rows, Window(height=1)]), focused_element=focus)
        self.key_bindings = keys
        self.answer = asyncio.get_running_loop().create_future()
        self.invalidate()
        return await self.answer

    async def interact(self, work: Awaitable[None]) -> None:
        """Drive the shell inside the terminal event loop and restore the user's screen even on error."""

        async def drive() -> None:
            try:
                await work
            except Exception as exc:  # noqa: BLE001 - propagate the original error through run_async
                self.exit(exception=exc)
            else:
                self.exit()

        await self.run_async(pre_run=lambda: self.create_background_task(drive()))


def finish(event: KeyPressEvent, result: str | None = None) -> None:
    """Resolve just the current panel; the next interaction stays in the same terminal."""
    app = event.app
    if isinstance(app, Screen):
        if app.answer is not None and not app.answer.done():
            app.answer.set_result(result)
    else:
        app.exit(result=result)


async def show(rows: list, keys: KeyBindings, focus: TextArea | None = None) -> str | None:
    """Render a panel in the session, or run it alone for a standalone prompt."""
    app = get_app_or_none()
    if isinstance(app, Screen):
        return await app.panel(rows, keys, focus)
    standalone = Application(
        layout=Layout(HSplit([Window(), *rows, Window(height=1)]), focused_element=focus),
        key_bindings=keys,
        style=theme(),
        full_screen=True,
    )
    standalone.ttimeoutlen = 0.1
    return await standalone.run_async()


def heading(title: str, detail: str) -> FormattedText:
    """A short title with an optional explanation above a picker."""
    parts = [("class:title", "  " + clip(title, width() - 3) + "\n")]
    if detail:
        parts.append(("class:muted", "  " + clip(detail, width() - 3) + "\n"))
    return FormattedText(parts)


def footer(keys: str, right: str = "") -> FormattedText:
    """Contextual shortcuts on the left and position or status on the right."""
    size = width()
    text = clip(keys, size - cell_len(right) - 5)
    gap = max(1, size - cell_len(text) - cell_len(right) - 4)
    return FormattedText([("class:muted", "  " + text + " " * gap + right)])


def listing(items: list[Option], selected: int, numbered: bool = False) -> FormattedText:
    """Show a scrolling list of choices with one highlighted row and aligned explanations."""
    if not items:
        return FormattedText([])
    count = min(8, max(1, get_app().output.get_size().rows - 9))
    start = max(0, min(selected - count + (2 if count > 1 else 1), len(items) - count))
    size = width()
    labels = [f"{i}. {label}" if numbered else label for i, (_, label, _) in enumerate(items, 1)]
    column = min(max(15, max(map(cell_len, labels)) + 2), max(12, size // 2))
    parts = []
    for i in range(start, min(len(items), start + count)):
        active = i == selected
        mark = ui.G.prompt if active else " "
        label = set_cell_size(clip(labels[i], column - 1), column)
        if parts:
            parts.append(("", "\n"))
        detail = clip(items[i][2], size - column - 2)
        parts.append(("class:palette-focus bold" if active else "", f"{mark} {label}"))
        if active:
            detail = set_cell_size(detail, max(0, size - column - 2))
        parts.append(("class:palette-focus" if active else "class:muted", detail))
    return FormattedText(parts)


async def pick(title: str, items: list[Option], detail: str = "", selected: int = 0) -> str | None:
    """Choose with arrows or a number. Escape returns to the previous panel."""
    keys = KeyBindings()

    @keys.add("up")
    @keys.add("down")
    @keys.add("tab")
    @keys.add("s-tab")
    def move(event: KeyPressEvent) -> None:
        nonlocal selected
        delta = -1 if event.key_sequence[0].key in ("up", "s-tab") else 1
        selected = (selected + delta) % len(items)

    @keys.add("enter")
    def accept(event: KeyPressEvent) -> None:
        finish(event, items[selected][0])

    @keys.add("escape", eager=True)
    @keys.add("c-c")
    @keys.add("c-d")
    def cancel(event: KeyPressEvent) -> None:
        finish(event)

    def digit(event: KeyPressEvent) -> None:
        finish(event, items[int(event.data) - 1][0])

    numbered = len(items) <= 9
    if numbered:
        for number in range(1, len(items) + 1):
            keys.add(str(number))(digit)

    def body() -> FormattedText:
        return listing(items, selected, numbered=numbered)

    def tips() -> FormattedText:
        move_hint = "Up/down move" + ui.G.sep + "Enter select"
        return footer(ui.G.sep.join((move_hint, "Esc back")), f"{selected + 1}/{len(items)}")

    return await show([window(lambda: heading(title, detail)), window(body), Window(height=1), window(tips, 1)], keys)


async def browse(title: str, items: list[Option], query: str = "") -> str | None:
    """Filter projects live; return the selected absolute path, an empty string for manual entry or None."""
    area = editor(query, "Search by project name or folder")
    keys = KeyBindings()
    selected = 0

    def reset(_: object) -> None:
        nonlocal selected
        selected = 0

    area.buffer.on_text_changed += reset

    def matches() -> list[Option]:
        needle = area.text.strip().casefold()
        found = [item for item in items if needle in " ".join(item).casefold()]
        if not needle:
            return found
        return sorted(
            found, key=lambda item: (not item[1].casefold().startswith(needle), needle not in item[1].casefold())
        )

    @keys.add("up")
    @keys.add("down")
    def move(event: KeyPressEvent) -> None:
        nonlocal selected
        direction = -1 if event.key_sequence[0].key == "up" else 1
        selected = (selected + direction) % max(1, len(matches()))

    @keys.add("enter")
    def accept(event: KeyPressEvent) -> None:
        results = matches()
        if results:
            finish(event, results[selected][0])
        elif area.text.strip():
            finish(event, area.text.strip())
        else:
            finish(event, "")

    @keys.add("c-l")
    def manual(event: KeyPressEvent) -> None:
        finish(event, "")

    @keys.add("escape", eager=True)
    @keys.add("c-c")
    @keys.add("c-d")
    def cancel(event: KeyPressEvent) -> None:
        finish(event)

    def results() -> FormattedText:
        found = matches()
        if not found:
            return FormattedText([("class:muted", "  No matches. Ctrl-L to enter a folder path.")])
        return listing(found, selected)

    def tips() -> FormattedText:
        total = len(matches())
        return footer(
            ui.G.sep.join(("Enter open", "Ctrl-L folder", "Esc back")), f"{selected + 1}/{total}" if total else ""
        )

    return await show(
        [
            window(lambda: heading(title, "")),
            window(results),
            Window(height=1, style="class:composer"),
            area,
            Window(height=1, style="class:composer"),
            window(tips, 1),
        ],
        keys,
        area,
    )


async def ask(title: str, detail: str, value: str, placeholder: str = "") -> str | None:
    """Edit a single value; leave it untouched on Escape."""
    area = editor(value, placeholder)
    keys = KeyBindings()

    @keys.add("enter")
    def accept(event: KeyPressEvent) -> None:
        finish(event, area.text.strip())

    @keys.add("escape", eager=True)
    @keys.add("c-c")
    @keys.add("c-d")
    def cancel(event: KeyPressEvent) -> None:
        finish(event)

    return await show(
        [
            window(lambda: heading(title, detail)),
            area,
            Window(height=1),
            window(lambda: footer(ui.G.sep.join(("Enter save", "Ctrl-U clear", "Esc back"))), 1),
        ],
        keys,
        area,
    )


def shortcuts() -> FormattedText:
    """The inline keyboard guide shown by ? or /help."""
    parts = [("class:title", "  Keyboard shortcuts\n")]
    for key, detail in SHORTCUTS:
        parts.extend([("class:accent", f"\n  {key:<14}"), ("", clip(detail, width() - 17))])
    return FormattedText(parts)


def choices(text: str, paths: dict[str, str]) -> list[str]:
    """Search the current level first. A one-word search also finds nested commands like /logs."""
    if not text.startswith("/"):
        return []
    prefix, _, partial = text[1:].lower().rpartition(" ")
    siblings = [name for name in paths if name.rpartition(" ")[0] == prefix]
    direct = [name for name in siblings if name.rpartition(" ")[2].startswith(partial)]
    if direct or not partial:
        return sorted(direct, key=lambda name: name.rpartition(" ")[2] != partial)
    if prefix:
        return [name for name in siblings if partial in name.rpartition(" ")[2]]
    candidates = [name for name in paths if not name.startswith(("dev inspect ", "templates show "))]
    matches = [name for name in candidates if partial in name]
    return matches or [name for name in candidates if partial in paths[name].lower()]


def back(text: str) -> str:
    """Go back one level, clearing a partial filter before leaving the group."""
    if not text.startswith("/") or text == "/":
        return ""
    parent = text[1:].rstrip().rpartition(" ")[0]
    return f"/{parent} " if parent else "/"


async def prompt(tag: str, paths: dict[str, str], history: list[str], initial: str = "") -> str:
    """Keep the composer below the filtered results, with inline shortcuts and session history."""
    screen = get_app_or_none()
    suggestion = screen.suggestion if isinstance(screen, Screen) else None
    placeholder = "Next: " + suggestion[0] if suggestion else "Type / for commands"
    area = editor(initial, placeholder)
    buf = area.buffer
    keys = KeyBindings()
    index = 0
    recalled = len(history)
    draft = ""
    guide = False
    branches = {name.rpartition(" ")[0] for name in paths if " " in name}

    def reset(_: object) -> None:
        nonlocal index, guide
        index, guide = 0, False

    buf.on_text_changed += reset

    def replace(text: str) -> None:
        buf.document = Document(text, len(text))

    def matches_now() -> list[str]:
        if recalled < len(history) and history[recalled] == buf.text:
            return []
        return choices(buf.text, paths)

    def results() -> FormattedText:
        if guide:
            return shortcuts()
        matches = matches_now()
        if not matches:
            if buf.text.startswith("/") and buf.text[1:].rpartition(" ")[0] in branches and buf.text not in history:
                return FormattedText([("class:muted", "  No matches. Press Esc to go back.")])
            return FormattedText([])
        prefix = buf.text[1:].rpartition(" ")[0]
        items = []
        for path in matches:
            label = path.removeprefix(prefix + " ") if prefix else "/" + path
            items.append((path, label, paths[path]))
        return listing(items, index)

    def tips() -> FormattedText:
        if guide:
            return footer("? or Esc to close")
        if not buf.text and suggestion:
            verb = "review" if suggestion[1].startswith("/run -- ") else "open"
            if suggestion[1] == "/edit":
                verb = "open and exit"
            text = f"Enter to {verb}" + ui.G.sep + "/ other commands"
        elif matches_now():
            text = ui.G.sep.join(("Up/down move", "Enter select", "Esc back"))
        elif buf.text:
            text = "Enter submit" + ui.G.sep + "Esc clear"
        else:
            text = "? shortcuts" + ui.G.sep + "Ctrl+D exit"
        return footer(text, "Simulation" if os.getenv("DS_FAKE") else "")

    @keys.add("up")
    @keys.add("down")
    def move(event: KeyPressEvent) -> None:
        nonlocal index, recalled, draft
        direction = -1 if event.key_sequence[0].key == "up" else 1
        matches = matches_now()
        if matches:
            index = (index + direction) % len(matches)
        elif history:
            if recalled < len(history) and history[recalled] != buf.text:
                recalled = len(history)
            if recalled == len(history):
                draft = buf.text
            recalled = max(0, min(len(history), recalled + direction))
            replace(history[recalled] if recalled < len(history) else draft)

    @keys.add("enter")
    @keys.add("tab")
    def choose(event: KeyPressEvent) -> None:
        nonlocal guide
        if guide:
            guide = False
            return
        matches = matches_now()
        tab = event.key_sequence[0].key == "c-i"
        if matches:
            path = matches[index]
            if tab or path in branches:
                replace("/" + path + " ")
                return
            finish(event, "/" + path)
        elif tab:
            if not buf.text:
                replace("/")
        elif buf.text.strip():
            finish(event, buf.text.strip())
        elif not buf.text and suggestion:
            finish(event, suggestion[1])

    @keys.add("/")
    def slash(_: KeyPressEvent) -> None:
        if buf.text == "/" or (buf.text.endswith(" ") and buf.text[1:-1] in branches):
            replace("/")
        else:
            buf.insert_text("/")

    @keys.add("?")
    def help_key(_: KeyPressEvent) -> None:
        nonlocal guide
        if buf.text in ("", "/") or guide:
            guide = not guide
        else:
            buf.insert_text("?")

    @keys.add("backspace")
    def delete(event: KeyPressEvent) -> None:
        if buf.text.endswith(" ") and buf.text[1:-1] in branches and buf.cursor_position == len(buf.text):
            replace(back(buf.text))
        else:
            buf.delete_before_cursor()

    @keys.add("escape", eager=True)
    def escape(_: KeyPressEvent) -> None:
        nonlocal guide
        if guide:
            guide = False
        else:
            replace(back(buf.text))

    @keys.add("c-c")
    def cancel(_: KeyPressEvent) -> None:
        nonlocal guide
        guide = False
        replace("")

    @keys.add("c-d")
    def leave(event: KeyPressEvent) -> None:
        finish(event, "/exit")

    panel = [
        window(results),
        Window(height=1, style="class:composer"),
        area,
        Window(height=1, style="class:composer"),
        window(tips, 1),
    ]
    return await show(panel, keys, area) or "/exit"
