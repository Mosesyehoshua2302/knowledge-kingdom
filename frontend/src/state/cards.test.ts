import { describe, expect, it } from "vitest";
import { makeCard } from "../test/fakes";
import { openCards, pickCard, progressOf } from "./cards";

describe("card selection", () => {
  const cards = [
    makeCard("a", { status: "cleared" }),
    makeCard("b", { status: "in_progress" }),
    makeCard("b-f1", { parent_card_id: "b" }),
    makeCard("c"),
  ];

  it("skips settled cards and cards whose follow-up exists", () => {
    expect(openCards(cards).map((c) => c.card_id)).toEqual(["b-f1", "c"]);
  });

  it("keeps the card being viewed, else the first open one", () => {
    expect(pickCard(cards, "a", new Set(), "learning")?.card_id).toBe("a");
    expect(pickCard(cards, null, new Set(), "learning")?.card_id).toBe("b-f1");
  });

  it("in Grill skips a card whose answer is on its way", () => {
    expect(pickCard(cards, null, new Set(["b-f1"]), "grill")?.card_id).toBe("c");
    expect(pickCard(cards, null, new Set(["b-f1"]), "learning")?.card_id).toBe("b-f1");
  });

  it("counts progress, with pending answers as done", () => {
    expect(progressOf(cards)).toEqual({ done: 2, total: 4 });
    expect(progressOf(cards, new Set(["c"]))).toEqual({ done: 3, total: 4 });
  });
});
