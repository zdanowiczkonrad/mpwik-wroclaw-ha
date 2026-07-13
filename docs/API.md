# MPWiK Wrocław eBOK — reverse-engineered API notes

Base: `https://ebok.mpwik.wroc.pl`
Frontend API base: `https://ebok.mpwik.wroc.pl/frontend-api/v1`

The site sits behind **Imperva/Incapsula** (CDN) and login is protected by
**Google reCAPTCHA v3** (site key `6Lf8vB8mAAAAALHS9a5UlXv-xuyTB8Vp_VFxSecZ`,
score-based, invisible). Imperva itself does **not** block plain HTTP clients
that send a normal browser `User-Agent`; it hands out `JSESSIONID` + Imperva
cookies on the first request. The hard part is the reCAPTCHA v3 score.

## Authentication

1. `GET /login` → sets Imperva cookies (`visid_incap_*`, `incap_ses_*`) and
   `JSESSIONID`, `SERVERG1`. The page `<meta name="csrf">` holds a bootstrap
   CSRF token (not needed for login itself).
2. Obtain a reCAPTCHA v3 token for action `login` (see below).
3. `POST /v1/login`
   - headers: `Content-Type: application/json`, `X-RECAPTCHA-TOKEN: <token>`
   - body: `{"login": "<email>", "password": "<password>"}`
   - success: HTTP 200/202, body `{status, home, ...}`; sets the authenticated
     session cookie. `403` = reCAPTCHA rejected (low score). `401` = bad
     credentials. If body carries `mfaPhone`, an SMS MFA step is required via
     `POST /v1/login/mfa` with `{login, sms_token}`.
4. Verify by `GET /frontend-api/v1/session/info` → `{csrf_token, user_login,
   account_id, session_creation_time, x_session_id}`.

### reCAPTCHA v3 replay (headless)

Tokens can be minted without a browser:

- `GET https://www.google.com/recaptcha/api.js?render=<sitekey>` → parse the
  current release version hash from `releases/<v>/`.
- `GET https://www.google.com/recaptcha/api2/anchor?ar=1&k=<sitekey>&co=<b64 origin>&hl=pl&v=<v>&size=invisible&cb=x`
  → parse `id="recaptcha-token" value="<c>"`.
- `POST https://www.google.com/recaptcha/api2/reload?k=<sitekey>` with
  `v,reason=q,c,k,co,hl,size=invisible,action=login` → response
  `["rresp","<token>",...]`.

**Score caveat:** reCAPTCHA v3 scores requests from **datacenter/cloud IPs**
near 0, so the backend returns `403` for those. From a **residential IP**
(a typical Home Assistant install) the score is high and login succeeds. This
is the same technique the Tauron/PGNiG HA integrations use.

## Account / payer discovery

The authenticated `/trust/*` HTML embeds the payer list in meta tags:

- `<meta name="user.accountId">` → account id
- `<meta name="user.login">` → email
- `<meta name="user.podmioty">` → JSON array of payers:
  `[{index, idPodmiotu, idKontaEBok, kod, nazwa, adres, glowny}]`

`kod` is the **client/payer code** shown in the UI as "Klient: NNNNNN".

## Data endpoints (all GET, authenticated, `{payer}` = payer `kod`)

| Endpoint | Shape |
|---|---|
| `/podmioty/{payer}/punkty-sieci?status=AKTYWNE` | `{punkty:[{id_punktu, numer, adres, aktywny, kod_podmiotu}]}` |
| `/podmioty/{payer}/punkty-sieci/{numer}/liczniki?status=AKTYWNE` | `{liczniki:[{id_zamontu, numer_punktu, adres_punktu, numer_fabryczny, nazwa_miejsca_montazu, termin_legalizacji, srednica, aktywny, data_zamontu}]}` |
| `/podmioty/{payer}/punkty-sieci/{numer}/odczyty/info` | `{rodzaje:[{rodzaj, etykieta, wskazanie:{precyzja}, zuzycie, srednia, typ:{wartosci:[{kod,etykieta}]}}]}` |
| `/podmioty/{payer}/punkty-sieci/{numer}/odczyty/miesieczne` | `{odczyty:[{licznik, data, wskazanie, zuzycie, srednia, typ}]}` |
| `/podmioty/{payer}/punkty-sieci/{numer}/odczyty/dobowe?dataOd=<iso>&dataDo=<iso>` | same as miesieczne, per day |
| `/podmioty/{payer}/punkty-sieci/{numer}/odczyty/godzinowe?dataOd&dataDo` | same, per hour |
| `/podmioty/{payer}/punkty-sieci/{numer}/zuzycia-podrzedne/miesieczne` | `{zuzycia:[{data, zuzycie}]}` — **subordinate/submeter usage to deduct** |
| `/podmioty/{payer}/punkty-sieci/{numer}/zuzycia-podrzedne/dobowe` | `{zuzycia:[{data, zuzycie}]}` |
| `/podmioty/{payer}/podsumowanie-salda` | `{saldo, naleznosci_biezace, naleznosci_ciagle, nadplata, odsetki, czy_dostepna_akcja_zaplac, ...}` |
| `/podmioty/{payer}/faktury` | `[{id_faktury, numer, data_wystawienia, brutto, do_zaplaty, status, rodzaj, termin_platnosci, zostalo_do_zaplaty, pdf, xml}]` |
| `/podmioty/{payer}/ostatnie-faktury` | `{data_wystawienia, kwota, liczba}` |
| `/podmioty/{payer}/umowy` | `[{id_umowy, numer, data_pocz, nazwa_platnika, kod_platnika}]` |
| `/podmioty/{payer}/dane-klienta`, `/dane-kontaktowe` | client / contact details |

### Reading fields

`data` is a local timestamp (no TZ). `wskazanie` = meter register value (m³,
cumulative). `zuzycie` = consumption in that period (m³). `srednia` = daily
average (m³). `typ` = reading type ("Rutynowy", telefoniczny, etc.).

### Submeter deduction

Example: a payer with a garden may expose two network points:

- `<main-point>` (address) — the **main** meter (`zuzycia-podrzedne` returns the
  garden usage to deduct).
- `<garden-point>` (address, *ogrodowy*) — the **garden submeter**.

Billing model:
- **Water supply (dostarczenie)** volume = main point own consumption.
- **Sewage disposal (odprowadzenie)** volume = main own consumption − subordinate
  (garden) consumption. Garden water goes to soil, not the sewer, so it is
  deducted from the sewage volume only.

The `zuzycia-podrzedne/miesieczne` endpoint on the main point already returns the
garden consumption, so the deduction is automatic. Points that are pure submeters
(the garden) should be excluded from standalone cost via the integration options.
