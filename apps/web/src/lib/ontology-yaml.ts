import { parse, stringify, YAMLParseError } from "yaml";

export type ParsePackResult =
  | { ok: true; pack: Record<string, unknown> }
  | { ok: false; message: string; line?: number; column?: number };

export function stringifyPack(pack: Record<string, unknown>): string {
  return stringify(pack, {
    lineWidth: 0,
    aliasDuplicateObjects: false,
    sortMapEntries: false,
  });
}

export function parsePack(text: string): ParsePackResult {
  try {
    const value = parse(text) as unknown;
    if (typeof value !== "object" || value === null || Array.isArray(value)) {
      return {
        ok: false,
        message: "YAML 顶层必须是 object，并包含 metadata 和 spec。",
      };
    }
    return { ok: true, pack: value as Record<string, unknown> };
  } catch (error) {
    if (error instanceof YAMLParseError) {
      const position = error.linePos?.[0];
      return {
        ok: false,
        message: error.message,
        line: position?.line,
        column: position?.col,
      };
    }
    return {
      ok: false,
      message: error instanceof Error ? error.message : "YAML 解析失败",
    };
  }
}
