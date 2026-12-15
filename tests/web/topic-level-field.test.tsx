import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { LearnerFields } from "../../src/web/components/learner-fields";

it("submits the chosen topic level and restores focus when the menu closes", () => {
  render(<form aria-label="Learner setup"><LearnerFields /></form>);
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


it("fills a beginner example without submitting or replacing an existing draft", () => {
  const onSubmit = vi.fn();
  render(<form aria-label="Learner setup" onSubmit={onSubmit}><LearnerFields /></form>);
  const form = screen.getByRole<HTMLFormElement>("form", { name: "Learner setup" });
  const article = screen.getByRole<HTMLTextAreaElement>("textbox", { name: /Tutorial or article/ });
  const example = screen.getByRole<HTMLButtonElement>("button", { name: "Try an example" });
  fireEvent.change(article, { target: { value: "My draft" } });
  expect(example.disabled).toBe(true);
  expect(article.value).toBe("My draft");
  expect(document.getElementById(article.getAttribute("aria-describedby") ?? "")?.textContent).toBe("8 / 3,000 characters");
  fireEvent.change(article, { target: { value: "" } });
  fireEvent.click(screen.getByRole("button", { name: "Topic level Beginner" }));
  fireEvent.click(screen.getByText("Advanced"), { detail: 1 });
  expect(new FormData(form).get("level")).toBe("advanced");
  fireEvent.click(example);
  expect(new FormData(form).get("article")).toMatch(/^An emergency fund/);
  expect(new FormData(form).get("level")).toBe("beginner");
  expect(document.activeElement).toBe(article);
  expect(onSubmit).not.toHaveBeenCalled();
});
