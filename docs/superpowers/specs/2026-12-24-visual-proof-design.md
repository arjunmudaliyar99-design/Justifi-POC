# Visual proof, focused sources, faster answers

Status: approved by Arjun on 24 December 2026 and built. Demo: Sunday 27 December 2026, 3 p.m. IST.

## Why
Lawyers are not technical, and moving between screens adds load during complex research. Justifi wants the answer and
visible proof of each citation on one screen, with sharp, focused content that does not feel like a web search.

## Goals
1. Clicking a citation shows the exact passage, highlighted, beside the answer.
2. New answers come from Indian Kanoon, Vaquill and the saved library only.
3. Answers use Justifi's structure: Headnotes / Synopsis, Judgment (Application to Facts), Layman Summary.
4. New answers cost less and arrive sooner, with no loss of quality.

## Not in this version
General web search for answers, a bulk download of the 12.8 million judgments, user accounts, and hosting.

## Must not happen
- A snapshot that shows different words from the quote, or a highlight on the wrong passage.
- A web page or our own text presented as a court copy.
- An answer that hides that the sources did not settle a point.

## Approaches considered
- **A. Legal databases on demand, proof panel in our page (recommended, follows Arjun's picks).** Small downloads, always current.
  Needs API keys.
- **B. Download the open dataset and search it here.** No per-search cost, but the files need a login, building an index is
  risky before Sunday, and it still has no page images.
- **C. Keep web search and only add snapshots.** Least work, but keeps the crawling, cost and wait Justifi objected to.

## Design

### Answer page
Order: Layman Summary; Headnotes / Synopsis (key holdings with citations); Judgment (Application to Facts); then short
sections for risks, next steps, and limitations. Nothing in the present answer is dropped: current fields map to these headings.
The 11 saved answers use the new layout without being rewritten, so they still match the PDFs already sent.

### Proof panel
Opens beside the answer; on a narrow screen it covers the page and can be closed. It shows the case, court, page or paragraph,
the highlighted snapshot, previous / next citation, and a link to the full source.
- **Court PDF:** a picture of the real page, highlighted, opened at that page.
- **No court PDF available:** the exact paragraph with its neighbours, highlighted, labelled "Text from Indian Kanoon" or
  "Text from Vaquill". Never labelled as a court copy.
- **Quote not located:** say so and link to the source. Never guess a highlight.

### Finding sources
1. The low-cost model turns the question into a few short legal search queries. No web search.
2. Kanoon and Vaquill are searched at the same time, together with the saved library.
3. Only matching passages are kept, duplicates are merged, and the best are sent to the writing model.
4. The writing model answers. Every quote is still checked word for word in code.
If one service fails, use the other and the library, and state it in limitations.
Search queries must leave out names of private parties, because they go to outside services.
"Powered by IKanoon" and the Vaquill credit are shown.

### Time and cost
Measure each step first. Then: remove web search, search in parallel, send fewer and better passages, and show progress while
the answer is written. Targets, not promises: first useful content within 20 seconds, full answer within 60 seconds, cost at
least halved from about $0.34.

### Quality check
Arjun's rule (24 Dec): answers must be clearly more advanced than now. Quality comes before speed and cost.
Sonnet 5.5 keeps writing the answers. Each answer must take a clear view, cover every part of the question, lead with binding
authority, separate what a case decided from what a party argued, give the strongest opposing argument, name the forum and any
deadline the sources support, and never use internal wording such as "the passages" or "P15".
Before switching, run the same 5 questions through the old and new versions: all quotes must match, the main authorities must
be at least as strong, and no part of a question may go unanswered. If a saving lowers quality, drop the saving.
An advocate's review is still needed for legal correctness.

## Constraints
- Keys only in `.env`: `INDIANKANOON_API_TOKEN`, `VAQUILL_API_KEY`.
- Vaquill terms (read 24 Dec): results may be used in products for our own clients, with the linked credit "Legal data by
  Vaquill AI". Offering it under a third party's brand needs a separate written agreement, so Vaquill must confirm in writing
  before Justifi launches with it. No bulk copying of the data.
- Without a key, the app answers new questions from the saved library and says so. Web search is not silently turned back on.

## Order of work
1. Proof panel and new layout (needs no keys).
2. Kanoon, then Vaquill.
3. Speed, cost and the quality comparison.
4. Full test and rehearsal by Sunday noon.

## Left to the builder
Colours, spacing, caching of snapshots, exact number of passages, and retry limits.
