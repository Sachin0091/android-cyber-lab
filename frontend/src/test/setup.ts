import "@testing-library/jest-dom/vitest";

// jsdom lacks these browser APIs used by the dashboard/recharts
// Mimic newer Chromium, where scrollIntoView returns a Promise (regression guard for effect cleanups)
Element.prototype.scrollIntoView = function () {
  return Promise.resolve() as unknown as void;
};
if (!("ResizeObserver" in globalThis)) {
  (globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}
