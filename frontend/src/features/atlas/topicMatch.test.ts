import { describe, expect, it } from "vitest";
import { recorded } from "../../test/fixtures";
import { exactTopic, filterTopics, TOPIC_MAX, validateTopic } from "./topicMatch";

const topics = recorded.topics.body;

describe("filterTopics", () => {
  it("returns every landscape, in the API's order, for an empty query", () => {
    expect(filterTopics(topics, "").map((t) => t.slug)).toEqual(topics.map((t) => t.slug));
    expect(filterTopics(topics, "   ")).toHaveLength(topics.length);
  });

  it("matches topic text, ignoring case and surrounding space", () => {
    expect(filterTopics(topics, "  RaG ").map((t) => t.slug)).toEqual(["rag"]);
    expect(filterTopics(topics, "HYPERSPECTRAL").map((t) => t.slug)).toEqual([
      "hyperspectral-image-fusion",
    ]);
  });

  it("matches the slug when the topic text does not contain the query", () => {
    // The topic is "hyperspectral image fusion"; only the slug has the hyphens.
    expect(filterTopics(topics, "hyperspectral-image").map((t) => t.slug)).toEqual([
      "hyperspectral-image-fusion",
    ]);
  });

  it("matches nothing for an unrelated query", () => {
    expect(filterTopics(topics, "quantum chromodynamics")).toEqual([]);
  });
});

describe("exactTopic", () => {
  it("finds a landscape by its full topic text or slug, ignoring case", () => {
    expect(exactTopic(topics, "Hyperspectral Image Fusion")?.slug).toBe(
      "hyperspectral-image-fusion",
    );
    expect(exactTopic(topics, "hyperspectral-image-fusion")?.slug).toBe(
      "hyperspectral-image-fusion",
    );
  });

  it("does not treat a partial match as exact", () => {
    expect(exactTopic(topics, "hyperspectral")).toBeUndefined();
    expect(exactTopic(topics, "")).toBeUndefined();
  });
});

describe("validateTopic", () => {
  it("trims and accepts 1 to 1000 characters", () => {
    expect(validateTopic("  graph neural networks  ")).toEqual({
      ok: true,
      topic: "graph neural networks",
    });
    expect(validateTopic("x")).toEqual({ ok: true, topic: "x" });
    expect(validateTopic("a".repeat(TOPIC_MAX)).ok).toBe(true);
  });

  it("refuses blank and over-long input with a fixed sentence", () => {
    expect(validateTopic("   ")).toEqual({ ok: false, message: "Enter a topic first." });
    expect(validateTopic("a".repeat(TOPIC_MAX + 1))).toEqual({
      ok: false,
      message: "A topic can be at most 1000 characters.",
    });
  });
});
