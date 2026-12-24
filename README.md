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
uvx saysupdated --demo
uvx saysupdated https://example.com/your-article
```

A real page usually takes about 25 seconds and sometimes a minute, because the archive is asked for one thing at a time. If the
archive is busy, `saysupdated` tries again for half a minute, shows that it is waiting, and then says that the archive is the
problem and not your page.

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
| `PERHAPS CHANGED` | The running text is the same, but something that may belong to it is not: an answer that opens on a click, a footnote, a few sentences after the end. It is printed. Often it is only the box about the author. |
| `SMALL EDIT` | Less than 5% of the words are new and less than 5% are gone. All of them are printed: one corrected price can be the whole point of an update. |
| `TEXT CHANGED` | More than that. |
| `CAN'T TELL` | No copy, no date, a cookie wall in the archive, a page built by JavaScript. The reason is printed. |

The two links at the end lead to both versions, so you never have to take its word for it.

## What it is careful about

- **An edit often comes before its date.** Somebody rewrites a page on Monday, the archive copies it on Tuesday, and the date
  moves on Friday. Compared with Tuesday's copy, nothing changed. So when little or nothing has changed, `saysupdated`
  also opens a copy at least 30 days older and says if the text changed before the date did. If there is no such copy, it says that
  an earlier edit cannot be ruled out.
- **Three dates, one page.** The date a reader sees, the one in the structured data and the one in the meta tags often
  disagree. All of them are shown, and the visible one leads. If the date seems to move by itself every day, it says so.
- **Numbers and signs are facts.** 3.5 is not 35, 5 MW is not 5 mW, ✓ is not ✗, and a table row is compared as a row. "The best
  lamps of 2025" may become 2026, but $2025 may not, and neither may "founded in 2015" become 2019.
- **An edit has neighbours.** If "Is it safe?" is still followed by the same next question, but the answer between them went from
  yes to no, that is an edit, however short. What is only new after the last sentence that both versions share is more often a
  teaser or a form, so alone it proves nothing. A whole new section there counts.
- **A moved paragraph is not a change**, and neither are quotation marks, commas, capital letters or new line breaks. If only
  punctuation differs, that is listed and not counted.
- **What stands around the article is shown too.** Changes in menus, teasers and boxes do not count, but the first few are printed,
  and `--all` prints the rest.

## How well it does

Measured on 22 December 2026 on 127 blog posts and guides from 126 companies, drawn at random from their sitemaps after the
rules were finished. Posts whose sitemap date was older than June 2025 were left out. (About 250 other pages were used while
writing it. Numbers from those would flatter it, so they are not quoted here.)

- **It had an answer for 50 of the 127.** Of the other 77, 31 never say that they were updated, 20 had no copy from before their
  date, 14 had no copy at all, 10 had no text without JavaScript, and 2 could not be read.
- **35 of the 50 verdicts were right.** All 14 times it said `NO TEXT CHANGE FOUND`, that was true.
- **9 were `PERHAPS CHANGED` when nothing in the article had changed.** What it printed were teasers, banners and labels.
- **6 were wrong, and all 6 claimed a change that was none:** a box about the author (twice), order forms after the article, a
  reading time in Japanese, a line of the table of contents, job titles in a box of their own. So of the 27 times it said
  `SMALL EDIT` or `TEXT CHANGED`, 21 were true. Look at the list before you believe the headline.
- **No change was missing, but some stood in the wrong list.** On 7 pages a part of the article, such as a heading, an answer or a
  row of prices, stood only under "not counted".

The judges were two runs of an AI model that did not see the code. They extracted both versions of each article in their own way,
gave their verdict first and opened the report afterwards. Two faults they found, the table of contents and pages that hold the article
twice, are fixed; the numbers above are from before that. 50 answers are a small sample: take this as a rough picture, not as a
rate with decimals.

## Limits

- It compares the copy with the page *now*. If there was an edit last week, it shows up as well, whatever the date says.
- An edit that was made between two copies cannot be dated more precisely than those copies.
- It has to guess where the article ends. Boxes in the middle of the text can get into the list, and a short text block that
  stands after the article may be listed under "outside the article".
- A year that only moves on is listed and not counted, even in the rare sentence where it matters ("works with Server 2026").
- It reads text. New pictures, videos and layouts are real work, and it does not see them.
- It reads the HTML as it was sent. Text that JavaScript loads later is missing, in the page and in the archive.
- Dates in the text of the page are understood in English, German, French, Spanish, Italian, Portuguese, Dutch, Russian and
  Chinese, and in number formats. In other languages it relies on the structured data.
- The address you give goes to the Internet Archive as it is. Leave out private links with a key in them.
- One page at a time, on purpose. It is meant for looking closely at a page you care about, not for sorting the web into good
  and bad sites.
- `NO TEXT CHANGE FOUND` means what it says. It does not mean that anybody meant to deceive you: many publishing systems
  move the date when somebody fixes a comma.

Copies come from the [Internet Archive](https://archive.org/donate), a non-profit library. If you use this often, give them
something.

MIT licence. Made by [Kadir Balalan](https://kadirbalalan.com), who builds LLM content pipelines and measures whether they worked.
