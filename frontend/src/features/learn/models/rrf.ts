/**
 * Reciprocal rank fusion for the lesson models: each item gets 1 / (k + rank) from every list it
 * appears in (rank from 1). Pure, so the models and their tests share one definition.
 */
export interface Fused {
  id: string;
  score: number;
  /** Contribution of each list, in list order; 0 where the item is absent. */
  parts: number[];
  /** Rank in each list, from 1; null where absent. */
  ranks: (number | null)[];
}

export function fuse(lists: readonly (readonly string[])[], k: number): Fused[] {
  const ids = [...new Set(lists.flat())];
  return ids
    .map((id) => {
      const ranks = lists.map((list) => {
        const i = list.indexOf(id);
        return i < 0 ? null : i + 1;
      });
      const parts = ranks.map((r) => (r === null ? 0 : 1 / (k + r)));
      return { id, score: parts.reduce((a, b) => a + b, 0), parts, ranks };
    })
    .sort((a, b) => b.score - a.score || a.id.localeCompare(b.id));
}

/** "1/61 + 1/62": the sum that gives an item's score, for showing the arithmetic. */
export function sumText(f: Fused, k: number): string {
  return f.ranks
    .filter((r): r is number => r !== null)
    .map((r) => `1/${String(k + r)}`)
    .join(" + ");
}
