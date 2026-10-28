"use client";

import {
  forceCenter,
  forceCollide,
  forceLink,
  forceManyBody,
  forceSimulation,
  forceX,
  forceY,
} from "d3-force";
import type { SimulationLinkDatum, SimulationNodeDatum } from "d3-force";
import Link from "next/link";
import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type PointerEvent as ReactPointerEvent,
} from "react";

import { Badge, InlineCode, StatusBadge } from "@/components/ontology/ui";
import type { Tone } from "@/components/ontology/ui";
import type { ActionTypeIndex, LinkTypeIndex, ObjectTypeIndex } from "@/lib/api";
import { formatCardinality, formatDataType } from "@/lib/format";

const WIDTH = 1000;
const HEIGHT = 640;
const NODE_WIDTH = 184;
const NODE_HEIGHT = 82;
const NODE_COLLISION_RADIUS = 112;
const MIN_ZOOM = 0.55;
const MAX_ZOOM = 2.4;

const NODE_COLORS = ["#0f766e", "#2563eb", "#7c3aed", "#c2410c", "#be123c", "#4d7c0f"];

type GraphNode = SimulationNodeDatum & {
  id: string;
  objectType: ObjectTypeIndex;
  title: string;
  propertyCount: number;
  degree: number;
  color: string;
};

type GraphLink = SimulationLinkDatum<GraphNode> & {
  id: string;
  linkType: LinkTypeIndex;
  label: string;
  curvature: number;
};

type GraphLayout = {
  nodes: GraphNode[];
  links: GraphLink[];
  ignoredLinks: number;
};

type Selection = { kind: "object"; id: string } | { kind: "link"; id: string } | null;

type ViewTransform = {
  x: number;
  y: number;
  k: number;
};

type OntologyMapProps = {
  objectTypes: ObjectTypeIndex[];
  linkTypes: LinkTypeIndex[];
  actionTypes: ActionTypeIndex[];
  basePath: string;
  publishedVersion: number;
};

function seededRandom(seed: number): () => number {
  let value = seed >>> 0;
  return () => {
    value += 0x6d2b79f5;
    let t = value;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

function displayNameOf(objectType: ObjectTypeIndex): string {
  return objectType.config.displayName ?? objectType.apiName;
}

function initialOf(value: string): string {
  const characters = Array.from(value.trim());
  return (characters[0] ?? "?").toUpperCase();
}

function truncate(value: string, maxLength: number): string {
  const characters = Array.from(value);
  if (characters.length <= maxLength) {
    return value;
  }
  return `${characters.slice(0, maxLength - 1).join("")}…`;
}

function buildLayout(
  objectTypes: ObjectTypeIndex[],
  linkTypes: LinkTypeIndex[],
): GraphLayout {
  const objects = [...objectTypes].sort((left, right) =>
    left.apiName.localeCompare(right.apiName),
  );
  const nodeIds = new Set(objects.map((objectType) => objectType.apiName));
  const validLinks = linkTypes
    .filter(
      (linkType) =>
        nodeIds.has(linkType.fromType) && nodeIds.has(linkType.toType),
    )
    .sort((left, right) => left.apiName.localeCompare(right.apiName));

  const degrees = new Map<string, number>();
  for (const link of validLinks) {
    degrees.set(link.fromType, (degrees.get(link.fromType) ?? 0) + 1);
    if (link.toType !== link.fromType) {
      degrees.set(link.toType, (degrees.get(link.toType) ?? 0) + 1);
    }
  }

  const nodes: GraphNode[] = objects.map((objectType, index) => {
    const angle =
      objects.length > 0 ? (index / objects.length) * Math.PI * 2 - Math.PI / 2 : 0;
    const radius = Math.min(WIDTH, HEIGHT) * 0.31;
    return {
      id: objectType.apiName,
      objectType,
      title: displayNameOf(objectType),
      propertyCount: objectType.config.properties?.length ?? 0,
      degree: degrees.get(objectType.apiName) ?? 0,
      color: NODE_COLORS[index % NODE_COLORS.length],
      x: WIDTH / 2 + Math.cos(angle) * radius,
      y: HEIGHT / 2 + Math.sin(angle) * radius,
    };
  });

  const pairCounts = new Map<string, number>();
  const links: GraphLink[] = validLinks.map((linkType) => {
    const pairKey = [linkType.fromType, linkType.toType].sort().join("::");
    const pairIndex = pairCounts.get(pairKey) ?? 0;
    pairCounts.set(pairKey, pairIndex + 1);
    return {
      id: linkType.apiName,
      linkType,
      label: linkType.config.displayName ?? linkType.apiName,
      source: linkType.fromType,
      target: linkType.toType,
      curvature:
        pairIndex === 0 ? 12 : (pairIndex % 2 === 0 ? 1 : -1) * (28 + (pairIndex - 1) * 10),
    };
  });

  const simulation = forceSimulation(nodes)
    .randomSource(seededRandom(20261028))
    .force(
      "link",
      forceLink<GraphNode, GraphLink>(links)
        .id((node) => node.id)
        .distance(255)
        .strength(0.45),
    )
    .force("charge", forceManyBody<GraphNode>().strength(-1080))
    .force("center", forceCenter<GraphNode>(WIDTH / 2, HEIGHT / 2))
    .force("x", forceX<GraphNode>(WIDTH / 2).strength(0.035))
    .force("y", forceY<GraphNode>(HEIGHT / 2).strength(0.05))
    .force(
      "collision",
      forceCollide<GraphNode>()
        .radius(NODE_COLLISION_RADIUS)
        .strength(1)
        .iterations(2),
    );
  simulation.stop();
  simulation.tick(420);

  for (const node of nodes) {
    node.x = clamp(
      node.x ?? WIDTH / 2,
      NODE_WIDTH / 2 + 24,
      WIDTH - NODE_WIDTH / 2 - 24,
    );
    node.y = clamp(
      node.y ?? HEIGHT / 2,
      NODE_HEIGHT / 2 + 24,
      HEIGHT - NODE_HEIGHT / 2 - 24,
    );
    node.vx = 0;
    node.vy = 0;
  }

  return {
    nodes,
    links,
    ignoredLinks: linkTypes.length - validLinks.length,
  };
}

function endpointNode(endpoint: GraphNode | string | number, nodeById: Map<string, GraphNode>) {
  return typeof endpoint === "object"
    ? endpoint
    : nodeById.get(String(endpoint)) ?? null;
}

function otherEndpointNode(link: GraphLink, nodeId: string): GraphNode | null {
  const endpoint = link.linkType.fromType === nodeId ? link.target : link.source;
  return typeof endpoint === "object" ? endpoint : null;
}

function nodeBoundary(from: GraphNode, to: GraphNode): { x: number; y: number } {
  const fromX = from.x ?? WIDTH / 2;
  const fromY = from.y ?? HEIGHT / 2;
  const dx = (to.x ?? WIDTH / 2) - fromX;
  const dy = (to.y ?? HEIGHT / 2) - fromY;
  const horizontal = Math.abs(dx) > 0.001 ? NODE_WIDTH / 2 + 7 : Number.POSITIVE_INFINITY;
  const vertical = Math.abs(dy) > 0.001 ? NODE_HEIGHT / 2 + 7 : Number.POSITIVE_INFINITY;
  const scale = Math.min(
    Math.abs(dx) > 0.001 ? horizontal / Math.abs(dx) : Number.POSITIVE_INFINITY,
    Math.abs(dy) > 0.001 ? vertical / Math.abs(dy) : Number.POSITIVE_INFINITY,
  );
  const safeScale = Number.isFinite(scale) ? scale : 0;
  return {
    x: fromX + dx * safeScale,
    y: fromY + dy * safeScale,
  };
}

function linkGeometry(link: GraphLink, nodeById: Map<string, GraphNode>) {
  const source = endpointNode(link.source, nodeById);
  const target = endpointNode(link.target, nodeById);
  if (!source || !target) {
    return null;
  }

  if (source.id === target.id) {
    const x = source.x ?? WIDTH / 2;
    const y = source.y ?? HEIGHT / 2;
    const top = y - NODE_HEIGHT / 2;
    const path = `M ${x - 28} ${top} C ${x - 92} ${top - 82}, ${x + 92} ${top - 82}, ${x + 28} ${top}`;
    return {
      path,
      labelX: x,
      labelY: top - 58,
      source,
      target,
    };
  }

  const start = nodeBoundary(source, target);
  const end = nodeBoundary(target, source);
  const dx = end.x - start.x;
  const dy = end.y - start.y;
  const length = Math.hypot(dx, dy) || 1;
  const normalX = -dy / length;
  const normalY = dx / length;
  const midX = (start.x + end.x) / 2;
  const midY = (start.y + end.y) / 2;
  const controlX = midX + normalX * link.curvature;
  const controlY = midY + normalY * link.curvature;
  return {
    path: `M ${start.x} ${start.y} Q ${controlX} ${controlY} ${end.x} ${end.y}`,
    labelX: 0.25 * start.x + 0.5 * controlX + 0.25 * end.x,
    labelY: 0.25 * start.y + 0.5 * controlY + 0.25 * end.y,
    source,
    target,
  };
}

function objectSearchText(node: GraphNode): string {
  const config = node.objectType.config;
  return [
    node.id,
    node.title,
    config.pluralDisplayName,
    config.description,
    ...(config.interfaces ?? []),
    ...(config.properties ?? []).flatMap((property) => [
      property.apiName,
      property.displayName,
      property.description,
      formatDataType(property.dataType),
    ]),
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
}

function linkSearchText(link: GraphLink): string {
  const config = link.linkType.config;
  return [
    link.id,
    link.label,
    config.description,
    link.linkType.fromType,
    link.linkType.toType,
    formatCardinality(link.linkType.cardinality),
    config.foreignKey?.fromProperty,
    config.foreignKey?.toProperty,
    config.join?.dataset,
    config.join?.fromProperty,
    config.join?.toProperty,
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
}

function riskTone(riskTier?: string): Tone {
  if (riskTier === "high" || riskTier === "critical") {
    return "danger";
  }
  if (riskTier === "medium") {
    return "warning";
  }
  if (riskTier === "low") {
    return "success";
  }
  return "neutral";
}

function zoomLabel(zoom: number): string {
  return `${Math.round(zoom * 100)}%`;
}

function centeredView(svg: SVGSVGElement | null): ViewTransform {
  if (!svg?.parentElement) {
    return { x: 0, y: 0, k: 1 };
  }
  const renderedWidth = svg.getBoundingClientRect().width;
  const visibleWidth = svg.parentElement.clientWidth;
  const scale = renderedWidth / WIDTH;
  if (!Number.isFinite(scale) || scale <= 0 || renderedWidth <= visibleWidth) {
    return { x: 0, y: 0, k: 1 };
  }
  return {
    x: -((renderedWidth - visibleWidth) / scale) / 2,
    y: 0,
    k: 1,
  };
}

export function OntologyMap({
  objectTypes,
  linkTypes,
  actionTypes,
  basePath,
  publishedVersion,
}: OntologyMapProps) {
  const graph = useMemo(
    () => buildLayout(objectTypes, linkTypes),
    [objectTypes, linkTypes],
  );
  const nodeById = useMemo(
    () => new Map(graph.nodes.map((node) => [node.id, node])),
    [graph.nodes],
  );

  const [query, setQuery] = useState("");
  const [selection, setSelection] = useState<Selection>(null);
  const [view, setView] = useState<ViewTransform>({ x: 0, y: 0, k: 1 });
  const [isPanning, setIsPanning] = useState(false);
  const svgRef = useRef<SVGSVGElement | null>(null);
  const panState = useRef<{
    pointerId: number;
    startX: number;
    startY: number;
    originX: number;
    originY: number;
  } | null>(null);

  const rawId = useId();
  const uid = rawId.replace(/[^a-zA-Z0-9_-]/g, "") || "ontology-map";
  const arrowId = `map-arrow-${uid}`;
  const activeArrowId = `map-arrow-active-${uid}`;
  const shadowId = `map-shadow-${uid}`;
  const searchId = `map-search-${uid}`;

  const normalizedQuery = query.trim().toLowerCase();
  const isSearching = normalizedQuery.length > 0;

  const searchMatches = useMemo(() => {
    const objectIds = new Set<string>();
    const linkIds = new Set<string>();
    const relatedNodeIds = new Set<string>();
    if (!isSearching) {
      return { objectIds, linkIds, relatedNodeIds };
    }
    for (const node of graph.nodes) {
      if (objectSearchText(node).includes(normalizedQuery)) {
        objectIds.add(node.id);
      }
    }
    for (const link of graph.links) {
      if (
        linkSearchText(link).includes(normalizedQuery) ||
        objectIds.has(link.linkType.fromType) ||
        objectIds.has(link.linkType.toType)
      ) {
        linkIds.add(link.id);
        relatedNodeIds.add(link.linkType.fromType);
        relatedNodeIds.add(link.linkType.toType);
      }
    }
    return { objectIds, linkIds, relatedNodeIds };
  }, [graph.links, graph.nodes, isSearching, normalizedQuery]);

  const selectedObjectId = selection?.kind === "object" ? selection.id : null;
  const selectedLinkId = selection?.kind === "link" ? selection.id : null;

  const selectedObject = selectedObjectId ? nodeById.get(selectedObjectId) ?? null : null;
  const selectedLink = selectedLinkId
    ? graph.links.find((link) => link.id === selectedLinkId) ?? null
    : null;

  const selectionHighlight = useMemo(() => {
    const nodeIds = new Set<string>();
    const linkIds = new Set<string>();
    if (selectedObjectId) {
      nodeIds.add(selectedObjectId);
      for (const link of graph.links) {
        if (link.linkType.fromType === selectedObjectId || link.linkType.toType === selectedObjectId) {
          linkIds.add(link.id);
          nodeIds.add(link.linkType.fromType);
          nodeIds.add(link.linkType.toType);
        }
      }
    } else if (selectedLink) {
      linkIds.add(selectedLink.id);
      nodeIds.add(selectedLink.linkType.fromType);
      nodeIds.add(selectedLink.linkType.toType);
    }
    return { nodeIds, linkIds };
  }, [graph.links, selectedLink, selectedObjectId]);

  const hasSelection = selection !== null;
  const searchSummary = isSearching
    ? `匹配 ${searchMatches.objectIds.size} 个对象 · ${searchMatches.linkIds.size} 条关系`
    : `已发布 v${publishedVersion} · ${graph.nodes.length} 个对象 · ${graph.links.length} 条关系${
        graph.ignoredLinks > 0 ? ` · ${graph.ignoredLinks} 条悬空关系未显示` : ""
      }`;

  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) {
      return;
    }
    const handleWheel = (event: WheelEvent) => {
      event.preventDefault();
      const point = clientToSvg(svg, event.clientX, event.clientY);
      if (!point) {
        return;
      }
      const factor = event.deltaY < 0 ? 1.12 : 0.89;
      setView((current) => {
        const nextZoom = clamp(current.k * factor, MIN_ZOOM, MAX_ZOOM);
        const ratio = nextZoom / current.k;
        return {
          k: nextZoom,
          x: point.x - (point.x - current.x) * ratio,
          y: point.y - (point.y - current.y) * ratio,
        };
      });
    };
    svg.addEventListener("wheel", handleWheel, { passive: false });
    return () => svg.removeEventListener("wheel", handleWheel);
  }, []);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setSelection(null);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  useEffect(() => {
    const recenter = () => setView(centeredView(svgRef.current));
    recenter();
    window.addEventListener("resize", recenter);
    return () => window.removeEventListener("resize", recenter);
  }, []);

  function selectObject(id: string, focus = false) {
    setSelection({ kind: "object", id });
    if (focus) {
      focusNode(id);
    }
  }

  function focusNode(id: string) {
    const node = nodeById.get(id);
    if (!node) {
      return;
    }
    setView((current) => {
      const zoom = Math.max(current.k, 1.05);
      return {
        k: zoom,
        x: WIDTH / 2 - (node.x ?? 0) * zoom,
        y: HEIGHT / 2 - (node.y ?? 0) * zoom,
      };
    });
  }

  function selectLink(id: string) {
    setSelection({ kind: "link", id });
  }

  function changeZoom(factor: number) {
    setView((current) => {
      const nextZoom = clamp(current.k * factor, MIN_ZOOM, MAX_ZOOM);
      const ratio = nextZoom / current.k;
      const centerX = WIDTH / 2;
      const centerY = HEIGHT / 2;
      return {
        k: nextZoom,
        x: centerX - (centerX - current.x) * ratio,
        y: centerY - (centerY - current.y) * ratio,
      };
    });
  }

  function handlePointerDown(event: ReactPointerEvent<SVGSVGElement>) {
    if (event.button !== 0) {
      return;
    }
    const target = event.target as Element;
    if (target.closest("[data-graph-interactive='true']")) {
      return;
    }
    panState.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      originX: view.x,
      originY: view.y,
    };
    event.currentTarget.setPointerCapture(event.pointerId);
    setIsPanning(true);
  }

  function handlePointerMove(event: ReactPointerEvent<SVGSVGElement>) {
    const pan = panState.current;
    if (!pan || pan.pointerId !== event.pointerId) {
      return;
    }
    const svg = svgRef.current;
    if (!svg) {
      return;
    }
    const start = clientToSvg(svg, pan.startX, pan.startY);
    const current = clientToSvg(svg, event.clientX, event.clientY);
    if (!start || !current) {
      return;
    }
    setView((value) => ({
      ...value,
      x: pan.originX + (current.x - start.x),
      y: pan.originY + (current.y - start.y),
    }));
  }

  function handlePointerUp(event: ReactPointerEvent<SVGSVGElement>) {
    if (panState.current?.pointerId === event.pointerId) {
      panState.current = null;
      setIsPanning(false);
      if (event.currentTarget.hasPointerCapture(event.pointerId)) {
        event.currentTarget.releasePointerCapture(event.pointerId);
      }
    }
  }

  const renderedLinks = graph.links
    .map((link) => ({
      link,
      geometry: linkGeometry(link, nodeById),
    }))
    .filter(
      (entry): entry is { link: GraphLink; geometry: NonNullable<ReturnType<typeof linkGeometry>> } =>
        entry.geometry !== null,
    );

  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_400px]">
      <div className="min-w-0 overflow-hidden rounded-2xl border border-ink/10 bg-white shadow-sm">
        <div className="flex flex-col gap-3 border-b border-ink/10 px-4 py-3 md:flex-row md:items-center">
          <div className="relative min-w-0 flex-1">
            <label htmlFor={searchId} className="sr-only">
              搜索本体图谱
            </label>
            <svg
              aria-hidden
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink/35"
            >
              <circle cx="11" cy="11" r="7" />
              <path d="m16.5 16.5 4 4" strokeLinecap="round" />
            </svg>
            <input
              id={searchId}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="搜索对象、属性、关系或接口…"
              className="w-full rounded-lg border border-ink/10 bg-white py-2 pl-9 pr-20 text-sm outline-none transition placeholder:text-ink/35 focus:border-accent/50 focus:ring-4 focus:ring-accent/10"
            />
            {query ? (
              <button
                type="button"
                onClick={() => setQuery("")}
                className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md px-2 py-1 text-xs font-medium text-ink/45 transition hover:bg-ink/5 hover:text-ink/70"
              >
                清除
              </button>
            ) : null}
          </div>

          <div className="flex items-center justify-between gap-3 md:justify-end">
            <span
              className={`hidden text-xs md:block ${
                isSearching ? "font-medium text-accent" : "text-ink/45"
              }`}
              aria-live="polite"
            >
              {searchSummary}
            </span>
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => changeZoom(0.86)}
                aria-label="缩小图谱"
                className="rounded-lg border border-ink/10 bg-white px-2.5 py-1.5 text-sm font-semibold text-ink/60 transition hover:bg-ink/5"
              >
                −
              </button>
              <span className="w-12 text-center text-[11px] font-medium tabular-nums text-ink/45">
                {zoomLabel(view.k)}
              </span>
              <button
                type="button"
                onClick={() => changeZoom(1.16)}
                aria-label="放大图谱"
                className="rounded-lg border border-ink/10 bg-white px-2.5 py-1.5 text-sm font-semibold text-ink/60 transition hover:bg-ink/5"
              >
                +
              </button>
              <button
                type="button"
                onClick={() => setView(centeredView(svgRef.current))}
                className="ml-1 rounded-lg border border-ink/10 bg-white px-2.5 py-1.5 text-xs font-semibold text-ink/60 transition hover:bg-ink/5"
              >
                适应画布
              </button>
            </div>
          </div>
        </div>

        <div className="md:hidden flex items-center justify-between gap-3 border-b border-ink/5 px-4 py-2 text-xs">
          <span className={isSearching ? "font-medium text-accent" : "text-ink/45"}>
            {searchSummary}
          </span>
          {graph.ignoredLinks > 0 ? (
            <span className="text-amber-700">{graph.ignoredLinks} 条悬空关系未显示</span>
          ) : null}
        </div>

        <div
          className="relative overflow-hidden bg-ink/[0.015]"
          style={{
            backgroundImage:
              "radial-gradient(circle, rgba(17,24,39,0.07) 1px, transparent 1px)",
            backgroundSize: "24px 24px",
          }}
        >
          <svg
            ref={svgRef}
            role="img"
            aria-label="本体图谱：对象类型为节点，关系类型为连线"
            viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
            className={`block h-[520px] w-[760px] max-w-none touch-none select-none md:h-[620px] md:w-full ${
              isPanning ? "cursor-grabbing" : "cursor-grab"
            }`}
            onPointerDown={handlePointerDown}
            onPointerMove={handlePointerMove}
            onPointerUp={handlePointerUp}
            onPointerCancel={handlePointerUp}
          >
            <defs>
              <marker
                id={arrowId}
                viewBox="0 0 10 10"
                refX="9"
                refY="5"
                markerWidth="7"
                markerHeight="7"
                orient="auto-start-reverse"
              >
                <path d="M 0 0 L 10 5 L 0 10 z" fill="#94a3b8" />
              </marker>
              <marker
                id={activeArrowId}
                viewBox="0 0 10 10"
                refX="9"
                refY="5"
                markerWidth="7"
                markerHeight="7"
                orient="auto-start-reverse"
              >
                <path d="M 0 0 L 10 5 L 0 10 z" fill="#0f766e" />
              </marker>
              <filter id={shadowId} x="-20%" y="-20%" width="140%" height="140%">
                <feDropShadow
                  dx="0"
                  dy="2"
                  stdDeviation="3"
                  floodColor="#111827"
                  floodOpacity="0.1"
                />
              </filter>
            </defs>

            <g transform={`translate(${view.x} ${view.y}) scale(${view.k})`}>
              {renderedLinks.map(({ link, geometry }) => {
                const isSelected = link.id === selectedLinkId;
                const isRelated = selectionHighlight.linkIds.has(link.id);
                const isSearchMatch = searchMatches.linkIds.has(link.id);
                const searchDim = isSearching && !isSearchMatch;
                const selectionDim = hasSelection && !isRelated;
                const dimmed = isSearching ? searchDim : selectionDim;
                const isManyToMany = link.linkType.cardinality === "many_to_many";
                const label = truncate(link.label, 16);
                const labelWidth = clamp(Array.from(label).length * 7.4 + 22, 48, 150);

                return (
                  <g
                    key={link.id}
                    data-graph-interactive="true"
                    role="button"
                    tabIndex={0}
                    aria-pressed={isSelected}
                    aria-label={`关系：${link.label}，${link.linkType.fromType} 到 ${link.linkType.toType}，${formatCardinality(link.linkType.cardinality)}`}
                    opacity={isSelected ? 1 : dimmed ? 0.18 : 1}
                    className="cursor-pointer outline-none transition-opacity"
                    onClick={() => selectLink(link.id)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        selectLink(link.id);
                      }
                    }}
                  >
                    <path
                      d={geometry.path}
                      fill="none"
                      stroke="transparent"
                      strokeWidth={20}
                      pointerEvents="stroke"
                    />
                    <path
                      d={geometry.path}
                      fill="none"
                      stroke={isSelected || isRelated ? "#0f766e" : "#94a3b8"}
                      strokeWidth={isSelected ? 2.6 : isRelated ? 2.1 : 1.5}
                      strokeDasharray={isManyToMany ? "6 5" : undefined}
                      markerEnd={`url(#${
                        isSelected || isRelated ? activeArrowId : arrowId
                      })`}
                      pointerEvents="none"
                    />
                    <g
                      transform={`translate(${geometry.labelX} ${geometry.labelY})`}
                      pointerEvents="none"
                    >
                      <rect
                        x={-labelWidth / 2}
                        y={-9}
                        width={labelWidth}
                        height={18}
                        rx={9}
                        fill={isSelected ? "#0f766e" : "#ffffff"}
                        stroke={isSelected ? "#0f766e" : "#e2e8f0"}
                        strokeWidth={1}
                      />
                      <text
                        textAnchor="middle"
                        y={3.4}
                        fill={isSelected ? "#ffffff" : "#475569"}
                        fontSize={10}
                        fontWeight={600}
                      >
                        {label}
                      </text>
                    </g>
                  </g>
                );
              })}

              {graph.nodes.map((node) => {
                const isSelected = node.id === selectedObjectId;
                const isRelated = selectionHighlight.nodeIds.has(node.id);
                const isSearchMatch = searchMatches.objectIds.has(node.id);
                const isSearchContext =
                  isSearching &&
                  !isSearchMatch &&
                  searchMatches.relatedNodeIds.has(node.id);
                const searchDim =
                  isSearching && !isSearchMatch && !isSearchContext;
                const selectionDim = hasSelection && !isRelated;
                const dimmed = isSearching ? searchDim : selectionDim;
                const opacity = isSelected
                  ? 1
                  : isSearchContext
                    ? 0.58
                    : dimmed
                      ? 0.22
                      : 1;
                const title = truncate(node.title, 20);

                return (
                  <g
                    key={node.id}
                    data-graph-interactive="true"
                    role="button"
                    tabIndex={0}
                    aria-pressed={isSelected}
                    aria-label={`对象类型：${node.title}，${node.propertyCount} 个属性，${node.degree} 条关系`}
                    transform={`translate(${node.x ?? 0} ${node.y ?? 0})`}
                    opacity={opacity}
                    className="cursor-pointer outline-none transition-opacity"
                    onClick={() => selectObject(node.id)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        selectObject(node.id);
                      }
                    }}
                  >
                    {isSelected ? (
                      <rect
                        x={-NODE_WIDTH / 2 - 6}
                        y={-NODE_HEIGHT / 2 - 6}
                        width={NODE_WIDTH + 12}
                        height={NODE_HEIGHT + 12}
                        rx={20}
                        fill="none"
                        stroke="#0f766e"
                        strokeOpacity={0.18}
                        strokeWidth={9}
                      />
                    ) : null}
                    {isSearchMatch && !isSelected ? (
                      <rect
                        x={-NODE_WIDTH / 2 - 5}
                        y={-NODE_HEIGHT / 2 - 5}
                        width={NODE_WIDTH + 10}
                        height={NODE_HEIGHT + 10}
                        rx={19}
                        fill="none"
                        stroke="#0f766e"
                        strokeOpacity={0.5}
                        strokeWidth={1.6}
                        strokeDasharray="5 4"
                      />
                    ) : null}
                    <rect
                      x={-NODE_WIDTH / 2}
                      y={-NODE_HEIGHT / 2}
                      width={NODE_WIDTH}
                      height={NODE_HEIGHT}
                      rx={16}
                      fill="#ffffff"
                      stroke={isSelected || isRelated ? "#0f766e" : "#e5e7eb"}
                      strokeWidth={isSelected || isRelated ? 2 : 1}
                      filter={`url(#${shadowId})`}
                    />
                    <circle
                      cx={-NODE_WIDTH / 2 + 22}
                      cy={0}
                      r={14}
                      fill={node.color}
                      fillOpacity={0.13}
                    />
                    <text
                      x={-NODE_WIDTH / 2 + 22}
                      y={4}
                      textAnchor="middle"
                      fill={node.color}
                      fontSize={11}
                      fontWeight={700}
                    >
                      {initialOf(node.title)}
                    </text>
                    <text
                      x={-NODE_WIDTH / 2 + 44}
                      y={-10}
                      fill="#111827"
                      fontSize={13.5}
                      fontWeight={650}
                    >
                      {title}
                    </text>
                    <text
                      x={-NODE_WIDTH / 2 + 44}
                      y={8}
                      fill="#64748b"
                      fontSize={10.5}
                    >
                      {node.propertyCount} 个属性 · {node.degree} 条关系
                    </text>
                    <text
                      x={-NODE_WIDTH / 2 + 44}
                      y={25}
                      fill="#94a3b8"
                      fontSize={9.5}
                      fontFamily="ui-monospace, SFMono-Regular, Menlo, monospace"
                    >
                      {truncate(node.id, 24)}
                    </text>
                  </g>
                );
              })}
            </g>
          </svg>

          <div className="pointer-events-none absolute bottom-3 left-3 rounded-full border border-ink/10 bg-white/90 px-3 py-1.5 text-[11px] text-ink/45 shadow-sm backdrop-blur">
            <span className="hidden md:inline">
              拖动空白处平移 · 滚轮缩放 · 点击节点或连线查看详情
            </span>
            <span className="md:hidden">左右拖动图谱 · 点击节点或连线查看详情</span>
          </div>
          {isSearching && searchMatches.objectIds.size === 0 && searchMatches.linkIds.size === 0 ? (
            <div className="pointer-events-none absolute inset-x-0 top-4 mx-auto w-fit rounded-full border border-amber-200 bg-amber-50 px-4 py-2 text-xs font-medium text-amber-800 shadow-sm">
              没有匹配的对象或关系，试试 display name、属性名或接口名。
            </div>
          ) : null}
        </div>

        <div className="flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-ink/10 px-4 py-3 text-[11px] text-ink/45">
          <span className="inline-flex items-center gap-2">
            <span className="h-3 w-5 rounded border border-ink/20 bg-white shadow-sm" />
            对象类型
          </span>
          <span className="inline-flex items-center gap-2">
            <span className="h-px w-7 bg-ink/35" />
            关系（from → to）
          </span>
          <span className="inline-flex items-center gap-2">
            <span className="w-7 border-t border-dashed border-ink/40" />
            多对多 / join
          </span>
          <Link href={`${basePath}/links`} className="ml-auto font-semibold text-accent">
            关系列表 →
          </Link>
        </div>
      </div>

      <aside className="min-w-0 rounded-2xl border border-ink/10 bg-white shadow-sm xl:sticky xl:top-6 xl:max-h-[calc(100vh-3rem)] xl:overflow-y-auto">
        {selectedObject ? (
          <ObjectDetail
            node={selectedObject}
            links={graph.links}
            actions={actionTypes}
            basePath={basePath}
            onSelectObject={(id) => selectObject(id, true)}
            onSelectLink={selectLink}
            onClear={() => setSelection(null)}
          />
        ) : selectedLink ? (
          <LinkDetail
            link={selectedLink}
            nodeById={nodeById}
            basePath={basePath}
            onSelectObject={(id) => selectObject(id, true)}
            onClear={() => setSelection(null)}
          />
        ) : (
          <MapOverview
            nodes={graph.nodes}
            links={graph.links}
            actions={actionTypes}
            basePath={basePath}
            onSelectObject={(id) => selectObject(id, true)}
          />
        )}
      </aside>
    </div>
  );
}

function clientToSvg(
  svg: SVGSVGElement,
  clientX: number,
  clientY: number,
): { x: number; y: number } | null {
  const matrix = svg.getScreenCTM();
  if (!matrix) {
    return null;
  }
  const point = svg.createSVGPoint();
  point.x = clientX;
  point.y = clientY;
  const transformed = point.matrixTransform(matrix.inverse());
  return { x: transformed.x, y: transformed.y };
}

function DetailHeader({
  eyebrow,
  title,
  subtitle,
  onClear,
}: {
  eyebrow: string;
  title: string;
  subtitle: string;
  onClear: () => void;
}) {
  return (
    <div className="flex items-start justify-between gap-3 border-b border-ink/10 px-5 py-4">
      <div className="min-w-0">
        <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-accent">
          {eyebrow}
        </p>
        <h2 className="mt-1 truncate text-xl font-semibold tracking-tight">{title}</h2>
        <p className="mt-1 truncate text-xs text-ink/45">{subtitle}</p>
      </div>
      <button
        type="button"
        onClick={onClear}
        aria-label="关闭详情"
        className="rounded-lg border border-ink/10 px-2 py-1 text-lg leading-none text-ink/40 transition hover:bg-ink/5 hover:text-ink"
      >
        ×
      </button>
    </div>
  );
}

function ObjectDetail({
  node,
  links,
  actions,
  basePath,
  onSelectObject,
  onSelectLink,
  onClear,
}: {
  node: GraphNode;
  links: GraphLink[];
  actions: ActionTypeIndex[];
  basePath: string;
  onSelectObject: (id: string) => void;
  onSelectLink: (id: string) => void;
  onClear: () => void;
}) {
  const config = node.objectType.config;
  const properties = config.properties ?? [];
  const interfaces = config.interfaces ?? [];
  const incidents = links.filter(
    (link) => link.linkType.fromType === node.id || link.linkType.toType === node.id,
  );
  const relatedActions = actions.filter(
    (action) => action.targetObjectType === node.id,
  );
  const neighbors = new Map<string, { node: GraphNode; links: GraphLink[] }>();
  for (const link of incidents) {
    const otherId =
      link.linkType.fromType === node.id
        ? link.linkType.toType
        : link.linkType.fromType;
    const other = otherEndpointNode(link, node.id);
    if (!other || other.id === node.id) {
      continue;
    }
    const entry = neighbors.get(otherId) ?? { node: other, links: [] };
    entry.links.push(link);
    neighbors.set(otherId, entry);
  }

  return (
    <div>
      <DetailHeader
        eyebrow="Object type"
        title={node.title}
        subtitle={node.objectType.apiName}
        onClear={onClear}
      />
      <div className="space-y-6 px-5 py-5">
        <section>
          <div className="flex flex-wrap gap-1.5">
            <Badge tone="accent">{properties.length} 个属性</Badge>
            <Badge>{incidents.length} 条关系</Badge>
            <Badge>{relatedActions.length} 个动作</Badge>
            <StatusBadge status={config.status} />
            {config.governance?.riskTier ? (
              <Badge tone={riskTone(config.governance.riskTier)}>
                风险 · {config.governance.riskTier}
              </Badge>
            ) : null}
          </div>
          <p className="mt-3 text-sm leading-6 text-ink/60">
            {config.description ?? "这个对象类型还没有业务描述。"}
          </p>
          <div className="mt-3 grid grid-cols-2 gap-2 text-xs">
            <div className="rounded-xl bg-ink/[0.025] px-3 py-2">
              <p className="text-ink/40">主键</p>
              <p className="mt-1 truncate font-mono text-[11px] text-ink/70">
                {node.objectType.primaryKey}
              </p>
            </div>
            <div className="rounded-xl bg-ink/[0.025] px-3 py-2">
              <p className="text-ink/40">标题键</p>
              <p className="mt-1 truncate font-mono text-[11px] text-ink/70">
                {node.objectType.titleKey}
              </p>
            </div>
          </div>
          {interfaces.length > 0 ? (
            <div className="mt-4">
              <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-ink/40">
                实现接口
              </p>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {interfaces.map((interfaceName) => (
                  <Badge key={interfaceName} tone="success">
                    {interfaceName}
                  </Badge>
                ))}
              </div>
            </div>
          ) : null}
        </section>

        <section>
          <div className="flex items-baseline justify-between gap-3">
            <h3 className="text-sm font-semibold">属性</h3>
            <span className="text-[11px] text-ink/40">{properties.length} 项</span>
          </div>
          {properties.length === 0 ? (
            <p className="mt-3 text-sm text-ink/45">这个对象还没有属性。</p>
          ) : (
            <ul className="mt-2 divide-y divide-ink/5">
              {properties.map((property) => (
                <li key={property.apiName} className="py-2.5">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium">
                        {property.displayName ?? property.apiName}
                      </p>
                      <div className="mt-1 flex flex-wrap items-center gap-1.5">
                        <InlineCode>{property.apiName}</InlineCode>
                        {property.required ? <Badge tone="accent">必填</Badge> : null}
                        {property.sensitive ? <Badge tone="warning">敏感</Badge> : null}
                      </div>
                    </div>
                    <span className="shrink-0 text-right text-[11px] leading-5 text-ink/50">
                      {formatDataType(property.dataType)}
                    </span>
                  </div>
                  {property.description ? (
                    <p className="mt-1 text-xs leading-5 text-ink/45">
                      {property.description}
                    </p>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </section>

        <section>
          <div className="flex items-baseline justify-between gap-3">
            <h3 className="text-sm font-semibold">关系</h3>
            <span className="text-[11px] text-ink/40">{incidents.length} 条</span>
          </div>
          {incidents.length === 0 ? (
            <p className="mt-3 text-sm text-ink/45">这个对象还没有已发布的关系。</p>
          ) : (
            <ul className="mt-2 space-y-2">
              {incidents.map((link) => {
                const outgoing = link.linkType.fromType === node.id;
                const other = otherEndpointNode(link, node.id);
                return (
                  <li key={link.id}>
                    <button
                      type="button"
                      onClick={() => onSelectLink(link.id)}
                      className="w-full rounded-xl border border-ink/10 bg-white px-3 py-2.5 text-left transition hover:border-accent/30 hover:bg-accent/[0.03]"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-sm font-medium">{link.label}</span>
                        <Badge>{formatCardinality(link.linkType.cardinality)}</Badge>
                      </div>
                      <p className="mt-1 text-xs text-ink/45">
                        {outgoing ? "→" : "←"} {other?.title ?? "未知对象"}
                      </p>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        {neighbors.size > 0 ? (
          <section>
            <h3 className="text-sm font-semibold">相邻对象</h3>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {[...neighbors.values()].map((entry) => (
                <button
                  key={entry.node.id}
                  type="button"
                  onClick={() => onSelectObject(entry.node.id)}
                  className="rounded-full border border-ink/10 bg-white px-3 py-1.5 text-xs font-medium text-ink/65 transition hover:border-accent/30 hover:text-accent"
                >
                  {entry.node.title} · {entry.links.length}
                </button>
              ))}
            </div>
          </section>
        ) : null}

        <section>
          <div className="flex items-baseline justify-between gap-3">
            <h3 className="text-sm font-semibold">关联动作</h3>
            <Link href={`${basePath}/actions`} className="text-[11px] font-semibold text-accent">
              全部动作 →
            </Link>
          </div>
          {relatedActions.length === 0 ? (
            <p className="mt-3 text-sm text-ink/45">
              没有以这个对象为目标发布动作；多目标动作可在动作列表中查看。
            </p>
          ) : (
            <ul className="mt-2 space-y-2">
              {relatedActions.map((action) => {
                const actionConfig = action.config;
                const risk = actionConfig.governance?.riskTier;
                return (
                  <li
                    key={action.apiName}
                    className="rounded-xl border border-ink/10 bg-ink/[0.015] px-3 py-2.5"
                  >
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-sm font-medium">
                        {actionConfig.displayName ?? action.apiName}
                      </span>
                      <StatusBadge status={actionConfig.status} />
                      {risk ? <Badge tone={riskTone(risk)}>风险 · {risk}</Badge> : null}
                      {actionConfig.governance?.autonomy?.requiresHumanApproval ? (
                        <Badge tone="warning">需审批</Badge>
                      ) : null}
                    </div>
                    {actionConfig.description ? (
                      <p className="mt-1.5 text-xs leading-5 text-ink/50">
                        {actionConfig.description}
                      </p>
                    ) : null}
                    <p className="mt-1.5 text-[11px] text-ink/40">
                      {actionConfig.parameters?.length ?? 0} 个参数 ·{" "}
                      {actionConfig.rules?.length ?? 0} 条规则
                    </p>
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}

function LinkDetail({
  link,
  nodeById,
  basePath,
  onSelectObject,
  onClear,
}: {
  link: GraphLink;
  nodeById: Map<string, GraphNode>;
  basePath: string;
  onSelectObject: (id: string) => void;
  onClear: () => void;
}) {
  const source = endpointNode(link.source, nodeById);
  const target = endpointNode(link.target, nodeById);
  const config = link.linkType.config;
  const foreignKey = config.foreignKey;
  const join = config.join;

  return (
    <div>
      <DetailHeader
        eyebrow="Relationship"
        title={link.label}
        subtitle={link.linkType.apiName}
        onClear={onClear}
      />
      <div className="space-y-6 px-5 py-5">
        <section>
          <div className="flex flex-wrap gap-1.5">
            <Badge tone="accent">{formatCardinality(link.linkType.cardinality)}</Badge>
            <StatusBadge status={config.status} />
          </div>
          <p className="mt-3 text-sm leading-6 text-ink/60">
            {config.description ?? "这条关系还没有业务描述。"}
          </p>
        </section>

        <section>
          <h3 className="text-sm font-semibold">连接对象</h3>
          <div className="mt-2 grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-2">
            {source ? (
              <button
                type="button"
                onClick={() => onSelectObject(source.id)}
                className="min-w-0 rounded-xl border border-ink/10 bg-white px-3 py-2.5 text-left transition hover:border-accent/30 hover:bg-accent/[0.03]"
              >
                <p className="text-[10px] uppercase tracking-[0.12em] text-ink/40">From</p>
                <p className="mt-1 truncate text-sm font-medium">{source.title}</p>
                <p className="mt-0.5 truncate font-mono text-[10px] text-ink/40">
                  {source.id}
                </p>
              </button>
            ) : (
              <span className="text-xs text-ink/40">未知对象</span>
            )}
            <span aria-hidden className="text-lg text-accent">
              →
            </span>
            {target ? (
              <button
                type="button"
                onClick={() => onSelectObject(target.id)}
                className="min-w-0 rounded-xl border border-ink/10 bg-white px-3 py-2.5 text-left transition hover:border-accent/30 hover:bg-accent/[0.03]"
              >
                <p className="text-[10px] uppercase tracking-[0.12em] text-ink/40">To</p>
                <p className="mt-1 truncate text-sm font-medium">{target.title}</p>
                <p className="mt-0.5 truncate font-mono text-[10px] text-ink/40">
                  {target.id}
                </p>
              </button>
            ) : (
              <span className="text-xs text-ink/40">未知对象</span>
            )}
          </div>
        </section>

        <section>
          <h3 className="text-sm font-semibold">连接方式</h3>
          <dl className="mt-2 space-y-2 text-xs">
            {foreignKey ? (
              <div className="rounded-xl bg-ink/[0.025] px-3 py-2.5">
                <dt className="text-ink/40">外键</dt>
                <dd className="mt-1 font-mono text-[11px] text-ink/70">
                  {foreignKey.fromProperty ?? "?"} → {foreignKey.toProperty ?? "?"}
                </dd>
              </div>
            ) : null}
            {join ? (
              <div className="rounded-xl bg-ink/[0.025] px-3 py-2.5">
                <dt className="text-ink/40">Join</dt>
                <dd className="mt-1 space-y-1 font-mono text-[11px] text-ink/70">
                  <p>{join.dataset ?? "dataset 未声明"}</p>
                  <p>
                    {join.fromColumn ?? "?"} → {join.toColumn ?? "?"}
                  </p>
                  <p>
                    {join.fromProperty ?? "?"} → {join.toProperty ?? "?"}
                  </p>
                </dd>
              </div>
            ) : null}
            {!foreignKey && !join ? (
              <p className="text-sm text-ink/45">没有声明外键或 join 映射。</p>
            ) : null}
          </dl>
        </section>

        <section className="rounded-xl border border-ink/10 bg-ink/[0.015] px-4 py-3">
          <p className="text-xs leading-5 text-ink/50">
            关系是只读结构信息。要修改 from / to、基数或 join，请前往
            <Link href={`${basePath}/designer`} className="ml-1 font-semibold text-accent">
              表单设计器
            </Link>
            。
          </p>
        </section>
      </div>
    </div>
  );
}

function MapOverview({
  nodes,
  links,
  actions,
  basePath,
  onSelectObject,
}: {
  nodes: GraphNode[];
  links: GraphLink[];
  actions: ActionTypeIndex[];
  basePath: string;
  onSelectObject: (id: string) => void;
}) {
  const sortedNodes = [...nodes].sort(
    (left, right) => right.degree - left.degree || left.title.localeCompare(right.title),
  );

  return (
    <div>
      <div className="border-b border-ink/10 px-5 py-5">
        <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-accent">
          Read-only map
        </p>
        <h2 className="mt-1 text-xl font-semibold tracking-tight">读图指南</h2>
        <p className="mt-2 text-sm leading-6 text-ink/55">
          对象类型是节点，关系类型是连线。点击任意节点查看业务说明、属性、相邻对象和关联动作；点击连线查看方向与连接方式。
        </p>
        <div className="mt-4 grid grid-cols-3 gap-2 text-center">
          <div className="rounded-xl bg-ink/[0.025] px-2 py-3">
            <p className="text-xl font-semibold tracking-tight">{nodes.length}</p>
            <p className="mt-1 text-[10px] text-ink/40">对象</p>
          </div>
          <div className="rounded-xl bg-ink/[0.025] px-2 py-3">
            <p className="text-xl font-semibold tracking-tight">{links.length}</p>
            <p className="mt-1 text-[10px] text-ink/40">关系</p>
          </div>
          <div className="rounded-xl bg-ink/[0.025] px-2 py-3">
            <p className="text-xl font-semibold tracking-tight">{actions.length}</p>
            <p className="mt-1 text-[10px] text-ink/40">动作</p>
          </div>
        </div>
      </div>

      <div className="px-5 py-5">
        <div className="flex items-baseline justify-between gap-3">
          <h3 className="text-sm font-semibold">对象清单</h3>
          <span className="text-[11px] text-ink/40">按关系数排序</span>
        </div>
        <ul className="mt-3 space-y-1.5">
          {sortedNodes.map((node) => {
            const actionCount = actions.filter(
              (action) => action.targetObjectType === node.id,
            ).length;
            return (
              <li key={node.id}>
                <button
                  type="button"
                  onClick={() => onSelectObject(node.id)}
                  className="flex w-full items-center gap-3 rounded-xl px-2.5 py-2 text-left transition hover:bg-ink/[0.035]"
                >
                  <span
                    aria-hidden
                    className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-xs font-bold"
                    style={{ backgroundColor: `${node.color}1f`, color: node.color }}
                  >
                    {initialOf(node.title)}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium">{node.title}</span>
                    <span className="mt-0.5 block truncate font-mono text-[10px] text-ink/40">
                      {node.id}
                    </span>
                  </span>
                  <span className="shrink-0 text-right text-[10px] leading-4 text-ink/40">
                    <span className="block">{node.degree} 关系</span>
                    <span className="block">{actionCount} 动作</span>
                  </span>
                  <span aria-hidden className="shrink-0 text-ink/25">
                    →
                  </span>
                </button>
              </li>
            );
          })}
        </ul>

        <div className="mt-5 flex flex-wrap gap-2">
          <Link
            href={`${basePath}/objects`}
            className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink/65 transition hover:bg-ink/5"
          >
            对象列表
          </Link>
          <Link
            href={`${basePath}/links`}
            className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink/65 transition hover:bg-ink/5"
          >
            关系列表
          </Link>
          <Link
            href={`${basePath}/designer`}
            className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white"
          >
            表单设计
          </Link>
        </div>
        <p className="mt-3 text-[11px] leading-5 text-ink/40">
          图谱只读取最新已发布本体，不写入 draft，也不执行动作。
        </p>
      </div>
    </div>
  );
}
