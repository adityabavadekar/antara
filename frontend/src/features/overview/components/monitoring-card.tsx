import { Panel, Row, Rows, TableScroll, Unavailable } from "@/components/layout/panel";
import { Status } from "@/components/layout/status";
import { api, errorMessage, type MonitoringStatus } from "@/lib/api";
import { fmtInt, fmtNum, fmtTime, sensorLabel } from "@/lib/format";

/** Served traffic, drift per sensor, and whether the retrain gate would fire, with its reason. */
export async function MonitoringCard() {
  let status: MonitoringStatus | null = null;
  let error: string | null = null;
  try {
    status = await api<MonitoringStatus>("/v1/monitoring/status");
  } catch (e) {
    error = errorMessage(e);
  }

  const retrain = status?.retrain ?? null;

  return (
    <Panel title="Drift per sensor and retrain decision" id="overview-monitoring" className="lg:col-span-3">
      {error || !status ? (
        <Unavailable>Monitoring status unavailable: {error ?? "no response"}</Unavailable>
      ) : status.available === false && !status.sensors?.length ? (
        <Unavailable>{status.reason ?? "Monitoring status unavailable"}</Unavailable>
      ) : (
        <>
        {status.available === false ? (
          <Unavailable className="border-b border-rule">
            Drift references unavailable: {status.reason ?? "no frame index"}. Traffic and the retrain
            decision are still shown.
          </Unavailable>
        ) : null}
        <div className="grid lg:grid-cols-[3fr_2fr] lg:divide-x lg:divide-rule">
          <TableScroll label="Per-sensor monitoring">
            <table className="w-full text-sm">
              <caption className="sr-only">Requests and drift per sensor</caption>
              <thead>
                <tr className="border-b border-rule text-left text-xs text-ink-muted">
                  <th scope="col" className="px-4 py-2 font-medium">Sensor</th>
                  <th scope="col" className="px-4 py-2 text-right font-medium">Requests</th>
                  <th scope="col" className="px-4 py-2 font-medium">Last request</th>
                  <th scope="col" className="px-4 py-2 text-right font-medium">Live BT</th>
                  <th scope="col" className="px-4 py-2 font-medium">Drift</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-rule">
                {(status.sensors ?? []).map((s) => {
                  const failed = (s.tests ?? []).filter((t) => t.drifted).map((t) => t.name);
                  return (
                    <tr key={s.sensor}>
                      <th scope="row" className="px-4 py-2 text-left font-normal whitespace-nowrap text-ink">
                        {sensorLabel(s.sensor)}
                      </th>
                      <td className="px-4 py-2 text-right tabular">{fmtInt(s.requests)}</td>
                      <td className="px-4 py-2 font-mono text-xs whitespace-nowrap text-ink-muted">
                        {s.last_request ? fmtTime(s.last_request) : "none"}
                      </td>
                      <td className="px-4 py-2 text-right whitespace-nowrap tabular">
                        {s.live ? `${fmtNum(s.live.bt_mean_k, 1)} K` : "-"}
                      </td>
                      <td className="px-4 py-2">
                        {s.drifted ? (
                          <Status tone="bad" className="whitespace-nowrap">
                            Drifted{failed.length ? `: ${failed.join(", ")}` : ""}
                          </Status>
                        ) : !s.reference ? (
                          <Status tone="neutral">{s.reason ?? "No reference"}</Status>
                        ) : s.live ? (
                          <Status tone="good">No drift</Status>
                        ) : (
                          <Status tone="neutral">No traffic</Status>
                        )}
                      </td>
                    </tr>
                  );
                })}
                {(status.sensors ?? []).length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-3 text-ink-muted">
                      No sensors reported.
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </TableScroll>

          <div className="border-t border-rule lg:border-t-0">
            <h3 className="flex flex-wrap items-center justify-between gap-2 border-b border-rule px-4 py-2.5 text-sm text-ink">
              Retrain decision
              {retrain ? (
                <Status tone={retrain.trigger ? "bad" : "good"}>
                  {retrain.trigger ? "Retrain triggered" : "No retrain"}
                </Status>
              ) : null}
            </h3>
            {retrain ? (
              <Rows>
                <Row label="Reason">{retrain.reason}</Row>
                <Row label="New frames">
                  <span className="tabular">
                    {fmtInt(retrain.new_frames)} / {fmtInt(retrain.min_new_frames)} needed
                  </span>
                </Row>
                <Row label="Last training run">
                  <span className="font-mono text-xs">
                    {retrain.last_training_run?.name ?? "none found"}
                  </span>
                </Row>
                <Row label="Days since last run">
                  <span className="tabular">{fmtNum(retrain.days_since_last_run, 1)}</span>
                </Row>
              </Rows>
            ) : (
              <Unavailable>No retrain decision reported.</Unavailable>
            )}
          </div>
        </div>
        </>
      )}
    </Panel>
  );
}
