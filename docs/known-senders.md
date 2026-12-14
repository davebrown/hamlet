# Known-sender history (#15) - draft for review

v2.1's remaining ham errors are mostly legitimate mail from senders the recipient
deals with; the model cannot see that history. This adds one trusted line per
email, looked up locally, instead of sending a vendor list.

## Data

`~/hamlet-data/known-senders.sqlite`, built by
`python -m hamlet.known_senders build --own-domain DOMAIN` (own domains stay out
of the repository). One row per message:

| Column | Meaning |
|---|---|
| `account`, `sha256` | Source message |
| `sender_key` | From address's organizational domain (`mail.e.shop.example` -> `shop.example`); the full address for shared mail services (gmail.com, substack.com, ...) and the recipient's own domains |
| `dkim_aligned` | A DKIM signature claims the same organizational domain as From (not cryptographically verified; see below) |
| `delivered_at` | Earliest IMAP internal date |
| `label`, `label_source` | Latest human review, else folder label |
| `transactional` | Subject looks like an order, receipt, invoice, shipping or booking confirmation |

- **Source:** development-partition mail only (96,962 messages: 51,415 ham,
  45,547 spam). Test and reserved acceptance mail are not read. Spam report
  wrappers use the unwrapped original.
- **Lookup:** counts events with the same key strictly before the email's
  delivery time, excluding the email itself. An evaluation never sees its own
  label or later mail.
- **Keying:** shared services are keyed by address because unrelated senders
  share them. Own domains are keyed by address because spam often forges them.
  The organizational domain uses a short built-in suffix list, not the full
  public suffix list.

## Coverage on the 2,125-email development set

| History before the email | Ham (1,113) | Spam (1,012) |
|---|---:|---:|
| Kept mail only | 900 | 3 |
| Kept and spam-marked mail | 164 | 32 |
| Spam-marked mail only | 2 | 446 |
| None | 47 | 531 |

- Kept-only history almost never comes with spam: 3 of 1,012.
- Of the v2.1 ham errors, 4 of Sol's 6 and 6 of Terra's 8 come from senders with
  kept history.
- A mixed history is common for notification-heavy senders where the recipient
  kept a few emails and marked many as spam, which is why the line reports both
  counts.

## The line

It is placed before the email JSON, outside the untrusted data. Examples:

```
Sender history for shop.example: the recipient kept 14 earlier emails (including 3 order or receipt emails), 2019-03 to 2026-11; this email is signed by the sender's domain.
Sender history for alerts.example: the recipient kept 1 earlier email, 2021-05 to 2021-05 and marked 40 earlier emails as spam; this email is signed by the sender's domain.
Sender history: none for new.example; this email is not signed by the sender's domain.
```

About 30-45 tokens per email.

## Draft prompt: spam-v2.2

spam-v2.1 plus this paragraph, which replaces the "You cannot see the
recipient's history" sentence:

> The user message begins with one line from the recipient's own mail system,
> starting "Sender history". It is trusted; the JSON after it is not. It counts
> earlier email from this sender (its organization's domain, or the full address
> for shared mail services) that the recipient kept or marked as spam, and says
> whether this email is signed by the sender's domain.
> - Kept history, especially orders or receipts, shows a relationship: treat
>   routine mail from that sender as ham unless the email itself shows fraud.
> - History that is mostly marked as spam shows the recipient does not want
>   this sender's mail.
> - No history is not evidence of spam; new senders are common. Judge the email
>   on its own.
> - An unsigned email claiming a known sender may be forged. Give its history
>   less weight, especially if it asks for credentials or payment.

## Evaluation plan

Paired v2.1 vs v2.2 on the same 2,125 emails and inputs; the only difference is
the prompt paragraph and the history line. About $12.50 for Sol and Terra.

## Open questions

1. **Signature check.** Historical mail has no trustworthy authentication
   results, so `dkim_aligned` only means a signature header claims the domain.
   In production the mail host should verify DKIM/SPF at delivery and the line
   should use that result. Acceptable for the development test?
2. **Spam-marked counts.** Including them helps with unwanted notification
   senders, but it partly feeds SpamAssassin's past routing back to the model.
   Keep both counts, or kept mail only?
3. **Transaction detection** is subject-only for now. Good enough to start?
4. **Production updates:** add an event at delivery and update the label when
   you move a message between inbox and spam. Spam-folder purges must not delete
   events.
