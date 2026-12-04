/**
 * Pure rules for the Atlas search box. The Atlas filters the stored landscapes on the client;
 * what counts as a new topic, and whether the server already has one under another name (an
 * alias), is the server's decision (`POST /api/landscapes`), never guessed here.
 */
import type { TopicSummary } from "../../api/types";

/** `CreateLandscapeRequest.topic`: 1 to 1000 characters. The server applies its own rules too. */
export const TOPIC_MAX = 1000;

export type TopicInput = { ok: true; topic: string } | { ok: false; message: string };

/** The contract's own limits, after trimming; nothing stricter (the server's sentence is shown). */
export function validateTopic(text: string): TopicInput {
  const topic = text.trim();
  if (topic.length === 0) return { ok: false, message: "Enter a topic first." };
  if (topic.length > TOPIC_MAX) {
    return { ok: false, message: `A topic can be at most ${String(TOPIC_MAX)} characters.` };
  }
  return { ok: true, topic };
}

function fold(text: string): string {
  return text.trim().toLocaleLowerCase("en");
}

/**
 * The stored landscapes whose topic text or slug contains the query, ignoring case. An empty
 * query matches all. Order is the API's order.
 */
export function filterTopics(topics: readonly TopicSummary[], query: string): TopicSummary[] {
  const q = fold(query);
  if (q === "") return [...topics];
  return topics.filter(
    (t) => fold(t.topic).includes(q) || t.slug.toLocaleLowerCase("en").includes(q),
  );
}

/** The stored landscape whose topic text or slug equals the query (ignoring case), if any. */
export function exactTopic(
  topics: readonly TopicSummary[],
  query: string,
): TopicSummary | undefined {
  const q = fold(query);
  if (q === "") return undefined;
  return topics.find((t) => fold(t.topic) === q || t.slug.toLocaleLowerCase("en") === q);
}
