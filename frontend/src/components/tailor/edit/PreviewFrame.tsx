"use client";

import { useEffect, useRef, useState } from "react";

/** US Letter at 96 dpi, which is what the templates are laid out for. */
const PAGE_WIDTH = 816;
/** `@page` margins do not apply on screen, so the page gets them here. */
const SCREEN_MARGINS = "<style>@media screen { html { padding: 0.6in 0.7in; background: #fff; } }</style>";

const withMargins = (html: string) =>
  html.includes("</head>") ? html.replace("</head>", `${SCREEN_MARGINS}</head>`) : SCREEN_MARGINS + html;

/** The rendered document, shrunk to fit. It is sandboxed, so its height cannot
 *  be measured: it fills the space available and scrolls inside. */
export default function PreviewFrame({ html, title }: { html: string; title: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const [box, setBox] = useState({ width: 0, height: 0 });

  useEffect(() => {
    if (!ref.current) return;
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      setBox({ width, height });
    });
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);

  const scale = Math.min(1, box.width / PAGE_WIDTH);

  return (
    <div ref={ref} className="relative flex-1 min-h-0 overflow-hidden">
      {scale > 0 && (
        <iframe
          sandbox=""
          // Named as focusable so the modal's Tab trap counts it, which lets
          // the keyboard reach the page and scroll it.
          tabIndex={0}
          srcDoc={withMargins(html)}
          title={title}
          className="absolute top-0 rounded-sm focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
          style={{
            background: "#fff",
            width: PAGE_WIDTH,
            height: box.height / scale,
            left: Math.max(0, (box.width - PAGE_WIDTH) / 2),
            transform: `scale(${scale})`,
            transformOrigin: "top left",
          }}
        />
      )}
    </div>
  );
}
