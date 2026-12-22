# saysupdated

**The page says it was updated. See what changed.**

Give it the address of one article. It finds the update date the page shows, goes to the Internet Archive for the last copy
that still showed the *older* date, and prints every sentence, table row and price that is different now.

```console
$ saysupdated --demo
says updated  2026-12-01  on the page: "Updated December 1, 2026"
              2026-12-01  JSON-LD
compared      the older file, dated 2025-11-03, 223 words
with          the page now, 223 words

SMALL EDIT
less than 1% of the words are new, less than 1% of the old ones are gone.

reworded (1)
  - Arlo 3 | 64 euros | can be replaced
  + Arlo 3 | 79 euros | can be replaced

only a date or year changed (2)
  - The best desk lamps of 2025
  + The best desk lamps of 2026
  - Updated November 3, 2025
  + Updated December 1, 2026
```

That is `saysupdated --demo`: a year between two dates, a new year in the headline, and one price.

## Who this is for

- You pay somebody to refresh your articles and want to see what you got.
- You refresh articles and want to show what you did.
- You are about to quote a page and want to know how old its facts are, whatever the date on top says.

## Try it

You need [uv](https://docs.astral.sh/uv/). No key, no account.

```bash
uvx --from git+https://github.com/kadirbalalan/saysupdated saysupdated --demo
uvx --from git+https://github.com/kadirbalalan/saysupdated saysupdated https://example.com/your-article
```

A real page takes about half a minute, because the archive is asked for one thing at a time.

```bash
saysupdated URL --since 2026-09-01        # "we refreshed it in September": compare with the last copy before that
saysupdated --files before.html after.html    # two saved files, no network
saysupdated URL --all                     # every change, not only the first five of each kind
saysupdated URL --json
```

## The answers

| Answer | Meaning |
|---|---|
| `NO TEXT CHANGE FOUND` | The article says the same, apart from dates and years. Those are listed too. |
| `SMALL EDIT` | Less than 5% of the words are new and less than 5% are gone. Every one is printed: one corrected price can be the whole point of an update. |
| `TEXT CHANGED` | More than that. |
| `CAN'T TELL` | No copy, no date, a cookie wall in the archive, a page built by JavaScript. The reason is printed. |

The two links at the end lead to both versions, so you never have to take its word for it.

## What it is careful about

- **An edit often comes before its date.** Somebody rewrites a page on Monday, the archive copies it on Tuesday, and the date
  moves on Friday. Compared with Tuesday's copy, nothing changed. So when little or nothing has changed, `saysupdated`
  also opens a copy at least 30 days older and says if the text changed before the date did.
- **Three dates, one page.** The date a reader sees, the one in the structured data and the one in the meta tags often
  disagree. All of them are shown, and the visible one leads. If the date seems to move by itself every day, it says so.
- **Numbers are facts.** 3.5 is not 35, 20% is not €20, and a table row is compared as a row.
- **A moved paragraph is not a change**, and neither are curly quotes or new line breaks. What differs in menus, teasers and
  boxes is counted in one line and kept out of the list, as far as the page lets the tool tell them apart.
- **When in doubt, it shows more.** It would rather print a change that is none than keep quiet about one that is.

## How well it does

Measured on 22 December 2026 on 39 blog posts that were drawn at random from the sitemaps of software companies, after the
code was finished. (89 other pages were used while writing it. Numbers from those would flatter it, so they are not quoted here.)

- **It had an answer for 16 of the 39.** Of the other 23, 10 pages never say that they were updated, 7 had no copy from before
  their date, 2 had no copy at all, 2 belong to sites that the archive does not hand out, 1 had no text without JavaScript and
  1 copy was of another page.
- **12 of the 16 verdicts were right.** All three times it said `NO TEXT CHANGE FOUND`, that was true.
- **The 4 wrong ones all claimed too much change.** The article was the same. What the tool listed was an author box, a byline
  in a new layout, sign-up forms and teasers below the text, and once a list of questions that the new page holds twice. In 12 of
  the 16 reports at least one line came from around the article. So read the list before you believe the headline.
- **It missed 3 small changes** in 2 of the 16 articles: a caption that differs by one space, and two list items of two words.

The judge was a separate AI model that did not see the code, extracted both versions of each article in its own way and wrote
down every disagreement. Sixteen pages are a small sample: take this as a rough picture, not as a rate with decimals.

## Limits

- It compares the copy with the page *now*. If there was an edit last week, it shows up as well, whatever the date says.
- An edit that was made between two copies cannot be dated more precisely than those copies.
- It has to guess where the article ends. Boxes without a telling name get into the list, and a list of sources that stands
  after the article may be left out of it.
- It reads text. New pictures, videos and layouts are real work, and it does not see them.
- It reads the HTML as it was sent. Text that JavaScript loads later is missing, in the page and in the archive.
- Dates in the text of the page are understood in English and in number formats. In other languages it relies on the
  structured data.
- One page at a time, on purpose. It is meant for looking closely at a page you care about, not for sorting the web into good
  and bad sites.
- `NO TEXT CHANGE FOUND` means what it says. It does not mean that anybody meant to deceive you: many publishing systems
  move the date when somebody fixes a comma.

Copies come from the [Internet Archive](https://archive.org/donate), a non-profit library. If you use this often, give them
something.

MIT licence. Made by [Kadir Balalan](https://kadirbalalan.com), who builds LLM content pipelines and measures whether they worked.
