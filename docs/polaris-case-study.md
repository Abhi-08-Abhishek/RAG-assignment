# Two questions from a flight manual

I wanted a reader to be able to check an answer against the original page of a flight manual. I tested the app on the FAA’s Principles of Flight chapter. One question needed a sentence. The other needed a drawing.

## What I built

I chose PostgreSQL for the original passages and Pinecone for meaning-based search. I wanted a separate path for diagrams so the reader could decide which pages to send to a vision model. I used AI coding assistance to implement and test the app.

The app combines keyword and vector results, reranks the passages and sends up to five to Groq. The model selects numbered lines. The server copies those lines from the source so the reader can check the wording.

## 1. A number in the text

**Question**

“What percentage of the atmosphere is nitrogen?”

**Retrieved excerpt from [FAA page 4-1](https://www.faa.gov/sites/faa.gov/files/06_phak_ch4_0.pdf#page=1)**

“The atmosphere is composed of 78 percent nitrogen”

**App answer**

“The atmosphere is composed of 78 percent nitrogen.”

Request `aca650748aab` · Groq GPT-OSS 20B · 3989 ms · 5 text passages · 0 images

| Search | Retrieved PDF pages in order |
|---|---|
| Keywords | 3,  4,  1,  3,  4 |
| Pinecone | 1,  3 |
| Combined | 3,  1,  4,  3,  4 |
| Reranked | 1,  3,  5,  4,  3 |

The answer gives the right percentage and names the right gas. I checked the same sentence on the original page. Keyword search put that page third, and vector search already had it first. Reranking recovered first place after the combined ranking put it second.

## 2. A color in a drawing

**Question**

“In Figure 4-8, what color is the large arrow from the small airplane toward the enlarged wingtip?”

**Retrieved excerpt from [FAA page 4-9](https://www.faa.gov/sites/faa.gov/files/06_phak_ch4_0.pdf#page=9)**

“Figure 4-8. Tip vortex.”

**App answer**

“I couldn’t verify that from this PDF. Try a more specific question or select a page.”

Request `027ad943a9b5` · Groq GPT-OSS 20B · 2259 ms · 5 text passages · 0 images

| Search | Retrieved PDF pages in order |
|---|---|
| Keywords | 6,  3,  7,  7,  3 |
| Pinecone | 9 |
| Combined | 9,  6,  3,  7,  7 |
| Reranked | 9,  6,  3,  7,  7 |

The large arrow is light green. The answer avoided guessing, but it left a question unanswered that a reader can settle at a glance.

### Where it first went wrong

Page 9 ranked first. All five retrieved passages were text, and the request contained no image. The page contains vector drawings and zero embedded raster images. Extracting image files alone missed the arrow. The first gap was in the evidence sent to the model.

### The first test I would run

I would run the same question twice with one vision model, the same passages and the same prompt. Only the second request would include the page image. A correct answer must identify the light green arrow and distinguish it from the blue lines.

If the model still misses a clearly visible arrow, I would inspect its raw reply and the citation checks. A correct reply rejected by the app would shift my diagnosis to validation.

### What changed

The page viewer can now render the whole page and send it to Gemini with the reader’s approval. The preview showed the arrow. The first live analysis returned HTTP 503. In a [later test](operations.md#release-status), Gemini identified the green arrow and cited PDF page 9.
