import { CircleCheck, CircleX, ShieldCheck } from "lucide-react";

import { EmptyState, NeedsApi, Panel, TableScroll } from "@/components/layout/panel";
import type { ModelCard, ModelInfo } from "@/lib/api";
import { fmtInt, fmtNum, sensorLabel } from "@/lib/format";
import type { ScoreRow } from "@/lib/model";
import { Scorecard } from "@/features/model/components/scorecard";

/** The model card (design.md 4, Governance): intended and out-of-scope use, data
 *  composition, per-sensor metrics, known failure modes and the promotion floor. Content comes
 *  from GET /v1/model/info `card`; nothing here is written by the frontend. */
export function GovernanceCard({ info, scores }: { info: ModelInfo; scores: { rows: ScoreRow[]; source: string } | null }) {
  const card: ModelCard | null | undefined = info.card;

  return (
    <Panel title="Model card" id="model-card">
      {card === undefined ? <NeedsApi endpoint="GET /v1/model/info → card" /> : null}
      {card === null ? (
        <EmptyState fix="register the served model from a finished run so the card can be derived.">
          The API returned no model card for this version.
        </EmptyState>
      ) : null}
      {card ? (
        <div className="divide-y divide-rule">
          <Section title="Intended use">
            {card.intended_use ? <p className="text-ink">{card.intended_use}</p> : <Missing what="intended use" />}
          </Section>
          <Section title="Out of scope">
            <List items={card.out_of_scope} what="out-of-scope uses" />
          </Section>
          <Section title="Data composition" flush>
            {card.data_composition?.length ? (
              <TableScroll label="Data composition">
                <table className="w-full text-sm">
                  <caption className="sr-only">Frames and windows per sensor used to train and test the model</caption>
                  <thead>
                    <tr className="border-b border-rule text-left text-xs text-ink-muted">
                      <th scope="col" className="px-4 py-2 font-medium">Sensor</th>
                      <th scope="col" className="px-4 py-2 text-right font-medium">Frames</th>
                      <th scope="col" className="px-4 py-2 font-medium">Train window</th>
                      <th scope="col" className="px-4 py-2 font-medium">Test window</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-rule">
                    {card.data_composition.map((d) => (
                      <tr key={d.sensor}>
                        <th scope="row" className="px-4 py-2 text-left font-normal whitespace-nowrap">{sensorLabel(d.sensor)}</th>
                        <td className="px-4 py-2 text-right tabular">{fmtInt(d.frames)}</td>
                        <td className="px-4 py-2 font-mono text-xs">{d.train_window ?? "not recorded"}</td>
                        <td className="px-4 py-2 font-mono text-xs">{d.test_window ?? "not recorded"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableScroll>
            ) : (
              <div className="px-4 pb-3">
                <Missing what="data composition" />
              </div>
            )}
          </Section>
          <Section title={`Per-sensor metrics${scores ? `, from ${scores.source}` : ""}`} flush>
            {scores?.rows.length ? (
              <Scorecard rows={scores.rows} caption="Test SSIM per sensor and gap, model card" />
            ) : (
              <div className="px-4 pb-3">
                <Missing what="per-sensor metrics" />
              </div>
            )}
            <p className="px-4 py-2 text-xs text-ink-muted">Per-regime metrics: not measured yet.</p>
          </Section>
          <Section title="Known failure modes">
            <List items={card.known_failure_modes} what="failure modes" />
            <p className="mt-1 text-xs text-ink-muted">Derived by the API from the logged test metrics.</p>
          </Section>
          <Section title="Promotion floor">
            {card.promotion_floor ? (
              <ul className="space-y-1 text-ink">
                <li className="flex items-center gap-2">
                  <ShieldCheck aria-hidden className="size-4 shrink-0 text-primary" />
                  {card.promotion_floor.min_value == null ? (
                    <>
                      No fixed {card.promotion_floor.metric.toUpperCase()} floor set (
                      <code>promote.min_value</code> is empty); the rules below still apply
                    </>
                  ) : (
                    <>
                      Test {card.promotion_floor.metric.toUpperCase()} at least{" "}
                      <span className="tabular">{fmtNum(card.promotion_floor.min_value, 3)}</span>
                    </>
                  )}
                </li>
                <Rule on={card.promotion_floor.require_no_sensor_regression}>No regression on any sensor against the serving version</Rule>
                <Rule on={card.promotion_floor.require_approval_tag}>A human approval tag on the version</Rule>
              </ul>
            ) : (
              <Missing what="promotion floor" />
            )}
          </Section>
        </div>
      ) : null}
    </Panel>
  );
}

function Section({ title, children, flush }: { title: string; children: React.ReactNode; flush?: boolean }) {
  return (
    <section className={flush ? "pt-3" : "px-4 py-3"}>
      <h3 className={`text-xs font-semibold text-ink-muted ${flush ? "px-4 pb-2" : "pb-1.5"}`}>{title}</h3>
      {children}
    </section>
  );
}

function List({ items, what }: { items: string[] | null | undefined; what: string }) {
  if (!items?.length) return <Missing what={what} />;
  return (
    <ul className="list-disc space-y-1 pl-5 text-ink">
      {items.map((x) => (
        <li key={x}>{x}</li>
      ))}
    </ul>
  );
}

function Rule({ on, children }: { on: boolean | undefined; children: React.ReactNode }) {
  const Icon = on ? CircleCheck : CircleX;
  return (
    <li className="flex items-center gap-2">
      <Icon aria-hidden className={`size-4 shrink-0 ${on ? "text-success" : "text-ink-muted"}`} />
      {children}: {on ? "required" : "not required"}
    </li>
  );
}

function Missing({ what }: { what: string }) {
  return <p className="text-ink-muted">Missing: the card records no {what}.</p>;
}
