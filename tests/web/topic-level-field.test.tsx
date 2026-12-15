import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { TopicLevelField } from "../../src/web/components/topic-level-field";

it("submits the chosen topic level and restores focus when the menu closes", () => {
  render(<form aria-label="Learner setup"><TopicLevelField /></form>);
  const form = screen.getByRole<HTMLFormElement>("form", { name: "Learner setup" });
  const trigger = screen.getByRole("button", { name: "Topic level Beginner" });

  expect(new FormData(form).get("level")).toBe("beginner");
  fireEvent.keyDown(trigger, { key: "ArrowDown" });
  const beginner = screen.getByRole("radio", { name: "Beginner" });
  expect(document.activeElement).toBe(beginner);
  fireEvent.keyDown(beginner, { key: "Escape" });
  expect(document.activeElement).toBe(trigger);
  expect(screen.queryByRole("radiogroup")).toBeNull();

  fireEvent.click(trigger);
  fireEvent.click(screen.getByText("Advanced"), { detail: 1 });
  expect(screen.getByRole("button", { name: "Topic level Advanced" })).toBe(trigger);
  expect(document.activeElement).toBe(trigger);
  expect(screen.queryByRole("radiogroup")).toBeNull();
  expect(new FormData(form).get("level")).toBe("advanced");
});
