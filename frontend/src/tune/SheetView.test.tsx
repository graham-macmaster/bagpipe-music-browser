import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { segment } from "../test/tunes";
import { cropStyle, SheetView } from "./SheetView";

describe("sheet view", () => {
  it("cropStyle scales and offsets", () => {
    const style = cropStyle([0.1, 0.2, 0.9, 0.6], [1000, 2000]);
    expect(style.ratio).toBeCloseTo(1);
    expect(parseFloat(style.image.width)).toBeCloseTo(125);
    expect(parseFloat(style.image.left)).toBeCloseTo(-12.5);
    expect(parseFloat(style.image.top)).toBeCloseTo(-50);
  });

  it("shows every page of a tune in order", () => {
    render(<SheetView segments={[segment(7), segment(8)]} mode="tune" />);
    expect(screen.getAllByRole("img").map((i) => i.getAttribute("src"))).toEqual([
      "/api/pages/7/image",
      "/api/pages/8/image",
    ]);
  });

  it("outlines the tune on the whole page", () => {
    render(<SheetView segments={[segment(7)]} mode="page" />);
    const outline = screen.getByTestId("outline");
    expect(parseFloat(outline.style.left)).toBeCloseTo(10);
    expect(parseFloat(outline.style.top)).toBeCloseTo(20);
    expect(parseFloat(outline.style.width)).toBeCloseTo(80);
    expect(parseFloat(outline.style.height)).toBeCloseTo(40);
  });

  it("explains an image the server cannot read, or that fails to load", () => {
    render(<SheetView segments={[segment(7, { crop: null, size: null }), segment(8)]} mode="tune" />);
    fireEvent.error(screen.getByRole("img"));
    const messages = screen.getAllByRole("alert");
    expect(messages).toHaveLength(2);
    expect(messages[0]).toHaveTextContent("run bagpipe load on its new location");
  });

  it("explains a tune with no pages", () => {
    render(<SheetView segments={[]} mode="tune" />);
    expect(screen.getByRole("alert")).toHaveTextContent("cannot be found");
  });
});
