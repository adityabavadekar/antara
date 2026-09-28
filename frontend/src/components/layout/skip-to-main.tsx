/** First focusable element in the DOM, so keyboard users reach content without
 *  traversing the header, nav and status line. */
export function SkipToMain() {
  return (
    <a
      href="#main"
      className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:border focus:border-rule focus:bg-surface focus:px-3 focus:py-2 focus:text-primary"
    >
      Skip to main content
    </a>
  );
}
