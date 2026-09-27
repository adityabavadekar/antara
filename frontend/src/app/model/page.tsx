import { PageHeader } from "@/components/layout/page-header";
import { Panel, Unavailable } from "@/components/layout/panel";
import {
  LineagePanel,
  ModelCardPanel,
  ServingPanel,
  VersionsPanel,
} from "@/features/model/components/model-sections";
import { api, errorMessage, type ModelInfo } from "@/lib/api";

export const dynamic = "force-dynamic";

export default async function Page() {
  let info: ModelInfo | null = null;
  let error: string | null = null;
  try {
    info = await api<ModelInfo>("/v1/model/info");
  } catch (e) {
    error = errorMessage(e);
  }

  return (
    <>
      <PageHeader title="Model" description="Model card, promotion history, lineage" />
      <div className="space-y-4 p-4 sm:p-6">
        {error || !info || info.available === false || !info.name ? (
          <Panel title="Model card" id="model-card">
            <Unavailable>
              {error
                ? `Model info unavailable: ${error}`
                : (info?.reason ?? info?.registry_reason ?? "Model info unavailable: the response did not match the contract")}
            </Unavailable>
          </Panel>
        ) : (
          <>
            <div className="grid gap-4 lg:grid-cols-[3fr_2fr]">
              <ModelCardPanel info={info} />
              <div className="space-y-4">
                <ServingPanel info={info} />
                <LineagePanel lineage={info.lineage} reason={info.registry_reason ?? null} />
              </div>
            </div>
            <VersionsPanel versions={info.versions ?? []} alias={info.alias} />
          </>
        )}
      </div>
    </>
  );
}
