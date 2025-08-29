import streamlit as st
import pandas as pd
import matplotlib.pyplot as plt

# Load transactions CSV if your fetcher saves it, or run fetcher inside here
df = pd.read_csv("transactions.csv")  # Example

st.title("📊 Personal Finance Tracker")

# Show Data
st.dataframe(df)

# Show spending by category
category_sum = df.groupby("Category")["Amount"].sum()

st.subheader("Spending by Category")
fig, ax = plt.subplots()
category_sum.plot(kind="bar", ax=ax)
st.pyplot(fig)
