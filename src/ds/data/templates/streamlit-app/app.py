"""Keep display code separate from the calculation."""

import streamlit as st

from {{pkg}}.data import totals

st.title("{{name}}")
sample = [("West", 4), ("East", 3), ("West", 1)]
st.table([{"Warehouse": key, "Units": value} for key, value in totals(sample).items()])
