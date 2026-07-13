# MPWiK Wrocław (eBOK) — Home Assistant integration

Custom [HACS](https://hacs.xyz/) integration that pulls water-usage, meter and
billing data from the **MPWiK Wrocław** eBOK portal
(<https://ebok.mpwik.wroc.pl/>) into Home Assistant, and computes your water /
sewage cost from configurable per-m³ tariffs.

It handles accounts with **multiple network points** and **submeters** — e.g. a
property that has a main meter plus a *garden (ogrodowy)* submeter whose usage is
deducted from the sewage volume.

## Features

- Auto-discovers every payer, network point and water meter on the account.
- Per network point:
  - **Meter reading** (cumulative m³, usable in the Energy-style water dashboard)
  - **Last daily usage**, **this-month usage**, **daily average**, **month forecast**
  - Diagnostic sensors: serial number, diameter, legalization & install dates
- Submeter deduction (main points only):
  - **Submeter usage** (e.g. garden), **billed water volume**, **billed sewage volume**
    (= main − submeter, since garden water doesn't enter the sewer)
- **Cost sensors** per point: water cost, sewage cost, total cost (this month),
  each using the tariffs below.
- Account finances: **balance**, **current liabilities**, **overpayment**,
  **last invoice** amount / due date / status.
- Two editable **tariff-rate `number` entities** (`PLN/m³`) for water supply and
  sewage disposal — change them from the UI and the cost sensors update live.

## Installation (HACS)

1. HACS → *Integrations* → ⋮ → **Custom repositories** → add this repository as an
   *Integration*.
2. Install **MPWiK Wrocław (eBOK)** and restart Home Assistant.
3. *Settings → Devices & Services → Add Integration → MPWiK Wrocław*.
4. Enter your eBOK **e-mail** and **password**.

Manual install: copy `custom_components/mpwik_wroclaw/` into your HA
`config/custom_components/` folder and restart.

## ⚠️ Login requirement (reCAPTCHA)

eBOK protects login with **Google reCAPTCHA v3** (score-based). reCAPTCHA scores
requests from **datacenter / cloud / VPN IP addresses near zero and rejects them**
(HTTP 403). Home Assistant must reach the portal from a normal **residential
connection** for login to succeed. This is the same constraint as the Tauron /
PGNiG Home Assistant integrations. Accounts that require **SMS (MFA)** login are
not supported headlessly.

## Options

*Settings → Devices & Services → MPWiK Wrocław → Configure:*

| Option | Meaning |
|---|---|
| **Water supply rate** | PLN per m³ for water delivery (also editable as a `number`). |
| **Sewage disposal rate** | PLN per m³ for sewage (also editable as a `number`). |
| **Deduction-only submeter points** | Points that are pure submeters (e.g. the garden meter). They get reading/usage sensors but **no standalone cost** — their usage is already deducted from the parent point's sewage volume. |
| **Update interval** | Poll interval in hours (default 6). |

If your address has a garden submeter, mark the **“… (ogrodowy)”** point as a
deduction-only submeter. The main point then reports:

```
billed water  = main meter monthly usage
billed sewage = main meter monthly usage − garden submeter monthly usage
water cost    = billed water  × water rate
sewage cost   = billed sewage × sewage rate
```

Cost/billing figures use the **monthly** usage series (matched by calendar month)
so the volumes are always consistent; the `billing_month` is exposed as an
attribute on the cost sensors.

## Data source / protocol

The integration talks to the portal's `frontend-api/v1` endpoints. The full
reverse-engineered protocol (auth, reCAPTCHA replay, endpoints and payload
shapes) is documented in [`docs/API.md`](docs/API.md).

## Disclaimer

Unofficial project, not affiliated with MPWiK Wrocław. It uses the same private
API as the eBOK web app; the API can change without notice.
