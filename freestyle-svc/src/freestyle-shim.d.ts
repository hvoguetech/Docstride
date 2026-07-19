// The published `freestyle` package exports VmSpec (and VmWith, VmTemplate, …) at RUNTIME
// (see index.mjs's export list) but omits them from its shipped `index.d.mts` — a types gap in the
// package. Declare the VmSpec builder surface we use so `import { VmSpec } from "freestyle"` and the
// spec chain typecheck. Runtime is unaffected (the class really is exported).
import "freestyle";

declare module "freestyle" {
  export class VmSpec {
    with(key: string, builder: unknown): VmSpec;
    repo(repo: string, path: string): VmSpec;
    workdir(path: string): VmSpec;
    runCommands(...commands: string[]): VmSpec;
    aptDeps(...deps: string[]): VmSpec;
    waitFor(command: string, config?: unknown): VmSpec;
    systemdService(service: {
      name: string;
      mode?: "oneshot" | "service";
      exec?: string[];
      bash?: string;
      env?: Record<string, string>;
    }): VmSpec;
    idleTimeoutSeconds(value: number): VmSpec;
    snapshot(): VmSpec;
  }
}
