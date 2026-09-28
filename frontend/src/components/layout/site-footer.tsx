"use client";

import { ExternalLink } from "@/components/layout/external-link";
import { apiUrl, type Links } from "@/lib/api";
import { usePoll } from "@/lib/use-poll";

const DEFAULT_REPO = "https://github.com/adityabavadekar/antara";

/** Policy links, operator-tool links from GET /v1/links, and the provenance line. Falls back
 *  to the default repo and the API's own /docs when the API predates contract v2. */
export function SiteFooter() {
  const links = usePoll<Links>("/v1/links", 0);
  const l = links.result?.state === "ok" ? links.result.data : null;
  const repo = l?.repo ?? DEFAULT_REPO;
  const note = !links.result
    ? "checking the API"
    : links.result.state === "missing"
      ? "needs API v2 /v1/links"
      : links.result.state === "error"
        ? "API unreachable"
        : undefined;

  return (
    <footer className="mt-8 border-t border-rule bg-surface text-xs text-ink-muted print-hidden">
      <div className="mx-auto grid max-w-screen-2xl gap-4 px-4 py-5 sm:grid-cols-3 sm:px-6">
        <section aria-labelledby="footer-tools">
          <h2 id="footer-tools" className="font-semibold text-ink">
            Operator tools
          </h2>
          <ul className="mt-2 space-y-1">
            <li>
              <ExternalLink href={l?.mlflow} missing={note ?? "set ANTARA_MLFLOW_PUBLIC_URL"}>
                MLflow: experiments and registry
              </ExternalLink>
            </li>
            <li>
              <ExternalLink href={l?.grafana} missing={note ?? "set ANTARA_GRAFANA_PUBLIC_URL"}>
                Grafana: latency, drift, traffic
              </ExternalLink>
            </li>
            <li>
              <ExternalLink href={apiUrl(l?.api_docs ?? "/docs")}>API reference (OpenAPI)</ExternalLink>
            </li>
            <li>
              <ExternalLink href={repo}>Source repository</ExternalLink>
            </li>
          </ul>
        </section>
        <section aria-labelledby="footer-policy">
          <h2 id="footer-policy" className="font-semibold text-ink">
            Policies
          </h2>
          <ul className="mt-2 space-y-1">
            <li>
              <ExternalLink href={`${repo}/blob/main/docs/frontend-features.md#accessibility-wcag-21-aa-also-unit-v`}>
                Accessibility: WCAG 2.1 AA
              </ExternalLink>
            </li>
            <li>
              <ExternalLink href={`${repo}/blob/main/docs/design.md#privacy`}>
                Data licensing and privacy
              </ExternalLink>
            </li>
            <li>
              <ExternalLink href={`${repo}/blob/main/docs/design.md#governance`}>Model governance</ExternalLink>
            </li>
          </ul>
        </section>
        <section aria-labelledby="footer-provenance">
          <h2 id="footer-provenance" className="font-semibold text-ink">
            Provenance
          </h2>
          <p className="mt-2">
            Every figure is read live from the Antara API, MLflow and Prometheus. Nothing on this site is
            illustrative: a value that is not measured is marked missing.
          </p>
          <p className="mt-2">
            Imagery: NOAA GOES-19 (public domain), JMA Himawari-9, ISRO MOSDAC INSAT-3DS (licensed, attribution
            required). Times are UTC.
          </p>
        </section>
      </div>
    </footer>
  );
}
