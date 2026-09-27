// src/app/inference/page.tsx
"use client";

import { useState } from "react";
import { requestInterpolation, InterpolateResponse } from "@/lib/api";

export default function InferencePage() {
  const [sensor, setSensor] = useState("insat3ds");
  const [date, setDate] = useState("2026-09-15");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<InterpolateResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function handleInterpolate(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError(null);

    try {
      const data = await requestInterpolation({ sensor, date });
      setResult(data);
    } catch (err: any) {
      setError(err.message || "Failed to trigger frame synthesis");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="p-8 max-w-6xl mx-auto space-y-6">
      <div className="border-b pb-4">
        <h1 className="text-2xl font-bold tracking-tight">Frame Interpolation (T₀ → T̂₁ → T₂)</h1>
        <p className="text-sm text-neutral-400 mt-1">
          Synthesize missing middle frames and validate Brightness Temperature bounds (180K–330K).
        </p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Controls Panel */}
        <div className="bg-neutral-900 border border-neutral-800 p-6 rounded-xl space-y-4">
          <h2 className="text-sm font-semibold text-neutral-200">Synthesis Configuration</h2>
          <form onSubmit={handleInterpolate} className="space-y-4">
            <div>
              <label className="block text-xs font-medium text-neutral-400 mb-1">Satellite Sensor</label>
              <select
                value={sensor}
                onChange={(e) => setSensor(e.target.value)}
                className="w-full bg-neutral-950 border border-neutral-800 rounded-lg px-3 py-2 text-sm text-neutral-200 focus:outline-none focus:border-blue-500"
              >
                <option value="goes19">GOES-19 (10m cadence)</option>
                <option value="himawari9">Himawari-9 (10m cadence)</option>
                <option value="insat3ds">INSAT-3DS (30m cadence)</option>
                <option value="insat3dr">INSAT-3DR (30m cadence)</option>
              </select>
            </div>

            <div>
              <label className="block text-xs font-medium text-neutral-400 mb-1">Target Date</label>
              <input
                type="date"
                value={date}
                onChange={(e) => setDate(e.target.value)}
                className="w-full bg-neutral-950 border border-neutral-800 rounded-lg px-3 py-2 text-sm text-neutral-200 focus:outline-none focus:border-blue-500"
              />
            </div>

            <button
              type="submit"
              disabled={loading}
              className="w-full bg-blue-600 hover:bg-blue-500 text-white font-medium py-2 rounded-lg text-sm transition-colors disabled:opacity-50"
            >
              {loading ? "Synthesizing Middle Frame..." : "Run Interpolation Pipeline"}
            </button>
          </form>
        </div>

        {/* Results & Visual Frame Inspection */}
        <div className="lg:col-span-2 space-y-6">
          {error && (
            <div className="p-4 bg-red-950/40 border border-red-800 text-red-300 text-sm rounded-xl">
              {error}
            </div>
          )}

          {/* Triplet Frame Visualization Cards */}
          <div className="grid grid-cols-3 gap-4">
            <div className="bg-neutral-900 border border-neutral-800 p-4 rounded-xl text-center space-y-2">
              <span className="text-xs font-mono text-neutral-400">Frame T₀</span>
              <div className="h-32 bg-neutral-950 rounded border border-neutral-800/60 flex items-center justify-center text-xs text-neutral-600">
                [Raw Satellite .h5]
              </div>
              <span className="text-[10px] text-neutral-500 block">Original Frame</span>
            </div>

            <div className="bg-neutral-900 border border-blue-500/40 p-4 rounded-xl text-center space-y-2">
              <span className="text-xs font-mono text-blue-400 font-semibold">Synthesized T̂₁</span>
              <div className="h-32 bg-blue-950/20 rounded border border-blue-900/50 flex items-center justify-center text-xs text-blue-400">
                {result ? "Interpolated Crop" : "[Pending Ingestion]"}
              </div>
              <span className="text-[10px] text-blue-400/80 block">Champion Model Output</span>
            </div>

            <div className="bg-neutral-900 border border-neutral-800 p-4 rounded-xl text-center space-y-2">
              <span className="text-xs font-mono text-neutral-400">Frame T₂</span>
              <div className="h-32 bg-neutral-950 rounded border border-neutral-800/60 flex items-center justify-center text-xs text-neutral-600">
                [Raw Satellite .h5]
              </div>
              <span className="text-[10px] text-neutral-500 block">Original Frame</span>
            </div>
          </div>

          {/* Pipeline Output Metadata */}
          {result && (
            <div className="bg-neutral-900 border border-neutral-800 p-6 rounded-xl grid grid-cols-3 gap-4 text-sm">
              <div>
                <p className="text-xs text-neutral-500">Pipeline Status</p>
                <p className="font-semibold text-neutral-200 mt-1 uppercase">{result.status}</p>
              </div>
              <div>
                <p className="text-xs text-neutral-500">Gap Duration</p>
                <p className="font-semibold text-neutral-200 mt-1">{result.requested_gap_min} mins</p>
              </div>
              <div>
                <p className="text-xs text-neutral-500">BT Spectrum Range</p>
                <p className={`font-semibold mt-1 ${result.valid_bt_range ? "text-emerald-400" : "text-red-400"}`}>
                  {result.valid_bt_range ? "Valid (180K - 330K)" : "Anomalous Kelvin Spectrum"}
                </p>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}