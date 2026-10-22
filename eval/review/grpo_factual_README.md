# GRPO factual review: how to fill in `grpo_factual.csv`

23 papers where the labelling could not decide whether GRPO matters to the paper. For each one,
read the sentences in `sentences_that_name_grpo` (they come from the paper's abstract; open the
`link` if you want more) and put ONE letter in the `answer` column:

| answer | choose it when... |
|---|---|
| **A** | the paper changes, extends or studies GRPO itself (a new GRPO variant, a GRPO analysis) |
| **B** | the paper trains a model with GRPO to do some other task (GRPO is the tool) |
| **C** | GRPO is only mentioned, used as a baseline, or listed as background |
| **D** | the paper builds on or is inspired by GRPO but proposes a different method |
| **X** | you cannot tell from what is shown. This is a fine answer; it is never guessed for you |

Tips
* Words like "outperforms GRPO" or "compared with GRPO" usually mean C.
* "We train X with GRPO" usually means B. "We propose ... GRPO" or "a modification of GRPO" means A.
* The AI's earlier verdicts are hidden on purpose, so your answers are independent of them.
* Leave `note` empty unless you want to say why.
* Sorted with the most GRPO mentions first, so the clearer ones come first.
