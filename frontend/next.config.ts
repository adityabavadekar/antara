import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Next writes AGENTS.md/CLAUDE.md into the package on every dev start. Repo
  // conventions live in docs/, not in generated files.
  agentRules: false,
  output: "export",
  images: { unoptimized: true },
};

export default nextConfig;
