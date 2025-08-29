# fetch_transactions.py
"""
Simple email transaction parser.
Run tests (no email): python fetch_transactions.py --test
To fetch from real email (after filling .env): python fetch_transactions.py --limit 200 --sender "alerts@bank.com"
"""

import os, re, imaplib, email, argparse
from email.header import decode_header
from bs4 import BeautifulSoup
from dateutil import parser as dateparser
import pandas as pd
from dotenv import load_dotenv
from datetime import datetime

# Load secrets from .env
load_dotenv()
EMAIL = os.getenv("EMAIL_ADDRESS")
PASSWORD = os.getenv("EMAIL_PASSWORD")
IMAP_SERVER = os.getenv("IMAP_SERVER", "imap.gmail.com")
IMAP_PORT = int(os.getenv("IMAP_PORT") or 993)
MAILBOX = os.getenv("MAILBOX", "INBOX")

# --- Small helpers ---------------------------------------------------------
def decode_mime_words(s):
    """Turn email headers into normal text."""
    if not s: return ""
    parts = decode_header(s)
    out = ""
    for part, enc in parts:
        if isinstance(part, bytes):
            out += part.decode(enc or "utf-8", errors="ignore")
        else:
            out += part
    return out

def get_body(msg):
    """Get a readable text body from an email message."""
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition")):
                payload = part.get_payload(decode=True)
                if payload:
                    return payload.decode(part.get_content_charset() or "utf-8", errors="ignore")
        # fallback to html -> text
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                html = part.get_payload(decode=True)
                if html:
                    soup = BeautifulSoup(html, "html.parser")
                    return soup.get_text(separator=" ", strip=True)
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            return payload.decode(msg.get_content_charset() or "utf-8", errors="ignore")
    return ""

def normalize_amount(s):
    """Turn '1,234.50' into float 1234.5"""
    if not s: return None
    s2 = s.replace(',', '').strip()
    s2 = re.sub(r'[^\d.\-]', '', s2)
    try:
        return float(s2)
    except:
        return None

# simple regex patterns
AMOUNT_PATTERNS = [
    r'(?:debited|withdrawn|spent|purchase|purchased|paid)\s.*?(?:₹|Rs\.|INR)?\s?([\d,]+(?:\.\d{1,2})?)',
    r'(?:credited|received|refund)\s.*?(?:₹|Rs\.|INR)?\s?([\d,]+(?:\.\d{1,2})?)',
    r'(?:₹|Rs\.|INR)\s?([\d,]+(?:\.\d{1,2})?)'
]

MERCHANT_PATTERNS = [
    r'\bat\s+([A-Z0-9][A-Za-z0-9 &\.\-/#]{2,60})',
    r'\bto\s+([A-Z0-9][A-Za-z0-9 &\.\-/#]{2,60})',
    r'\bvia\s+([A-Z0-9][A-Za-z0-9 &\.\-/#]{2,60})',
    r'UPI(?: ID)?[:\s]+([A-Za-z0-9\.\-_@]+)'
]

DATE_REGEX = r'\b\d{1,2}[-/ ](?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|\d{1,2})[-/ ]\d{2,4}\b'

def parse_transaction(text, msg_date=None):
    """Try to find amount, txn_type, merchant, date in text."""
    if not text: return None
    t = ' '.join(text.split())
    amount = None
    txn_type = None
    for pat in AMOUNT_PATTERNS:
        m = re.search(pat, t, re.IGNORECASE)
        if m:
            amount = normalize_amount(m.group(1))
            lower = m.group(0).lower()
            if re.search(r'\b(debit|debited|withdrawn|spent|purchase|paid)\b', lower):
                txn_type = 'debit'
            if re.search(r'\b(credit|credited|received|refund)\b', lower):
                txn_type = 'credit'
            break
    if amount is None:
        m = re.search(r'(?:₹|Rs\.|INR)?\s?([\d,]+(?:\.\d{1,2})?)', t)
        if m:
            amount = normalize_amount(m.group(1))

    merchant = None
    for mp in MERCHANT_PATTERNS:
        mm = re.search(mp, t, re.IGNORECASE)
        if mm:
            merchant = mm.group(1).strip(' .,-')
            break

    date = None
    if msg_date:
        try:
            date = dateparser.parse(msg_date) if isinstance(msg_date, str) else msg_date
        except:
            date = None
    if date is None:
        md = re.search(DATE_REGEX, t, re.IGNORECASE)
        if md:
            try:
                date = dateparser.parse(md.group(0), dayfirst=True)
            except:
                date = None

    if amount is not None:
        return {"amount": amount, "txn_type": txn_type or "unknown", "merchant": merchant or "", "date": date}
    return None

# sample emails for testing (no login needed)
SAMPLES = [
    "Your a/c XXXX has been debited by Rs. 1,250.00 on 25-Aug-2025 at AMAZON IN. Avl bal: Rs. 8,750.50",
    "Rs. 499 debited using UPI to zomato@upi on 24/08/2025. Thank you.",
    "Your account has been credited with INR 5,000 on 23 Aug 2025 via IMPS. Ref: IMPS12345"
]

def fetch_and_parse(limit=200, sender=None, test=False):
    rows = []
    if test:
        for s in SAMPLES:
            parsed = parse_transaction(s)
            if parsed:
                if parsed['date'] is None:
                    parsed['date'] = datetime.now()
                rows.append(parsed)
        df = pd.DataFrame(rows)
        df['Date'] = pd.to_datetime(df['date'])
        df['Amount'] = df['amount']
        df['Category'] = 'Uncategorized'
        return df

    # connect to IMAP and fetch real emails
    mail = imaplib.IMAP4_SSL(IMAP_SERVER, IMAP_PORT)
    mail.login(EMAIL, PASSWORD)
    mail.select(MAILBOX)
    criteria = 'ALL' if not sender else f'(FROM "{sender}")'
    status, data = mail.search(None, criteria)
    ids = data[0].split()
    ids = ids[-limit:]
    for mid in ids:
        status, raw = mail.fetch(mid, '(RFC822)')
        msg = email.message_from_bytes(raw[0][1])
        body = get_body(msg)
        msg_date = None
        if msg.get('Date'):
            try:
                msg_date = email.utils.parsedate_to_datetime(msg.get('Date'))
            except:
                msg_date = None
        parsed = parse_transaction(body, msg_date)
        if parsed:
            rows.append(parsed)

    if not rows:
        print("No transactions found or parsed.")
        return pd.DataFrame()

    df = pd.DataFrame(rows)
    df['Date'] = pd.to_datetime(df['date'])
    df['Amount'] = df['amount'].astype(float)
    df = df[['Date', 'merchant', 'txn_type', 'Amount']]
    df = df.rename(columns={'merchant': 'Merchant', 'txn_type': 'txn_type'})
    df['Category'] = 'Uncategorized'
    out = f"transactions_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    df.to_csv(out, index=False)
    print("Saved", out)
    return df

# CLI
if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument('--limit', type=int, default=200)
    parser.add_argument('--sender', type=str, default=None)
    parser.add_argument('--test', action='store_true')
    args = parser.parse_args()
    df = fetch_and_parse(limit=args.limit, sender=args.sender, test=args.test)
    print(df.head(10))
def categorize(merchant: str) -> str:
    merchant = merchant.lower()
    if "amazon" in merchant:
        return "Shopping"
    elif "zomato" in merchant or "swiggy" in merchant:
        return "Food"
    elif "uber" in merchant or "ola" in merchant:
        return "Travel"
    elif "imps" in merchant or "neft" in merchant:
        return "Transfers"
    else:
        return "Others"

# Apply it
df["Category"] = df["merchant"].apply(categorize)
# Save transactions to CSV
df.to_csv("transactions.csv", index=False)
print("✅ Transactions saved to transactions.csv")
