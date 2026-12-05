/**
 * Made-up data for the lesson models (Example): help pages and rankings written by hand to
 * show how each search fails. Nothing here comes from a paper.
 */

/** Headings of the models, for the lesson's "On this page" list. */
export const MODEL_TITLES = {
  "hybrid-walkthrough": "Follow one question through both searches",
  "rank-fusion": "Try the merge",
} as const;

/** Made-up rankings (Example): A is first by keyword but last by meaning; B is third in both. */
export const KEYWORD = ["A", "C", "B", "D", "E", "F"] as const;
export const MEANING = ["C", "D", "B", "E", "F", "A"] as const;
/** Where A and B swap: 1/(k+1) + 1/(k+6) = 2/(k+3) gives k = 9. */
export const FLIP_K = 9;

/** Four made-up help pages (Example). */
export const PAGES: Record<string, string> = {
  d1: "Refund policy for internet orders",
  d2: "XPS-9320 driver downloads",
  d3: "Returning items bought in store",
  d4: "Laptop buying guide",
};

export interface Walk {
  question: string;
  wanted: string;
  keyword: [string, string][];
  keywordNote: string;
  meaning: [string, string][];
  caption: string;
}

export const WALKS: readonly Walk[] = [
  {
    question: "Can I return a laptop I bought online?",
    wanted: "d1",
    keyword: [
      ["d3", "shares “return” and “bought”"],
      ["d4", "shares “laptop”"],
    ],
    keywordNote: "The refund page shares no word with the question.",
    meaning: [
      ["d1", "closest in meaning"],
      ["d3", "also about returns"],
      ["d2", "loosely related: laptops"],
    ],
    caption:
      "Keyword search never sees the refund page, because it shares no word with the question. Meaning search ranks it first. The merged list keeps it in the top two, below a page both searches liked. Putting the best page first is the job of reranking.",
  },
  {
    question: "XPS-9320 driver",
    wanted: "d2",
    keyword: [["d2", "contains “XPS-9320” and “driver”"]],
    keywordNote: "No other page contains these words.",
    meaning: [
      ["d4", "close: also about laptops"],
      ["d2", "the code carries little meaning"],
      ["d1", "distant"],
    ],
    caption:
      "Only keyword search ranks the driver page first: the code is an exact string. Meaning search puts a loosely related page above it. The merged list puts the driver page first because both searches found it.",
  },
];
