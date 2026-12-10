import { useEffect, useRef, useState } from "react";
import * as d3 from "d3";

// Palet en tokens overgenomen van Futuro (gevalideerd, colorblind-safe) — zie index.css --viz-*
const LIJN = "#2a78d6";      // --viz-1: één reeks, 'direct beschikbaar saldo'
const GRID = "#e6e9f2";
const AXIS = "#c3c9d6";
const INK_SOFT = "#475467";
const MUTED = "#8892a6";
const BAD = "#e5484d";       // status: onder minimum (altijd met tekstlabel)

const fmtK = (n: number) => {
  const a = Math.abs(n);
  if (a >= 1e6) return `${(n / 1e6).toLocaleString("nl-NL", { maximumFractionDigits: 1 })} mln`;
  if (a >= 1e3) return `${Math.round(n / 1e3).toLocaleString("nl-NL")}k`;
  return n.toLocaleString("nl-NL");
};
const fmtEur = (n: number) => "€ " + Math.round(n).toLocaleString("nl-NL");
const fmtDatum = (d: Date) => d.toLocaleDateString("nl-NL", { day: "numeric", month: "short", year: "numeric" });

function useSize<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [w, setW] = useState(600);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver((entries) => setW(entries[0].contentRect.width));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return { ref, w };
}

function Tooltip({ html, x, y }: { html: string; x: number; y: number }) {
  if (!html) return null;
  return (
    <div
      className="pointer-events-none absolute z-10 rounded-lg border border-line bg-surface px-2.5 py-1.5 text-[12px] shadow-lg"
      style={{ left: x + 12, top: y + 8, whiteSpace: "nowrap" }}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}

export interface SaldoData {
  peildatum: string;
  einddatum: string;
  begin_beschikbaar: number;
  minimum: number | null;
  ondergrens: number;
  dagen: { datum: string; beschikbaar: number }[];
  laagste: { datum: string; saldo: number };
}

/** Saldoverloop (direct beschikbaar) per dag als traplijn, met minimum- en kredietgrens als
 *  gelabelde referentielijnen, het laagste punt direct gelabeld, en crosshair + tooltip. */
export function SaldoChart({ data }: { data: SaldoData }) {
  const { ref, w } = useSize<HTMLDivElement>();
  const svgRef = useRef<SVGSVGElement>(null);
  const [tip, setTip] = useState({ html: "", x: 0, y: 0 });
  const H = 300;
  const m = { t: 18, r: 18, b: 28, l: 58 };

  useEffect(() => {
    const svg = d3.select(svgRef.current);
    svg.selectAll("*").remove();
    if (w < 80) return;
    const iw = w - m.l - m.r, ih = H - m.t - m.b;
    const start = new Date(data.peildatum + "T00:00:00");
    const eind = new Date(data.einddatum + "T00:00:00");
    const punten = [{ d: start, v: data.begin_beschikbaar },
      ...data.dagen.map((p) => ({ d: new Date(p.datum + "T00:00:00"), v: p.beschikbaar }))];
    punten.push({ d: eind, v: punten[punten.length - 1].v });

    const waarden = punten.map((p) => p.v);
    let lo = Math.min(...waarden, data.minimum ?? Infinity);
    const hi = Math.max(...waarden);
    if (lo < 0) lo = Math.min(lo, data.ondergrens);
    const x = d3.scaleTime().domain([start, eind]).range([0, iw]);
    const y = d3.scaleLinear().domain([Math.min(0, lo), hi * 1.05]).nice().range([ih, 0]);
    const g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);

    g.append("g").call(d3.axisLeft(y).ticks(6).tickFormat((d) => fmtK(+d)).tickSize(-iw))
      .call((s) => s.select(".domain").remove())
      .call((s) => s.selectAll(".tick line").attr("stroke", GRID))
      .call((s) => s.selectAll("text").attr("fill", MUTED).attr("font-size", 11));
    g.append("g").attr("transform", `translate(0,${ih})`)
      .call(d3.axisBottom(x).ticks(Math.min(12, Math.floor(iw / 70))).tickSize(0).tickPadding(8)
        .tickFormat((d) => (d as Date).toLocaleDateString("nl-NL", { month: "short", year: "2-digit" })))
      .call((s) => s.select(".domain").attr("stroke", AXIS))
      .call((s) => s.selectAll("text").attr("fill", INK_SOFT).attr("font-size", 11));
    if (y.domain()[0] < 0) {
      g.append("line").attr("x1", 0).attr("x2", iw).attr("y1", y(0)).attr("y2", y(0)).attr("stroke", AXIS);
    }

    // referentielijnen (tekst in inkt-tokens, nooit alleen kleur)
    const grens = (v: number, label: string, kleur: string) => {
      g.append("line").attr("x1", 0).attr("x2", iw).attr("y1", y(v)).attr("y2", y(v))
        .attr("stroke", kleur).attr("stroke-width", 1.25).attr("stroke-dasharray", "4 4");
      g.append("text").attr("x", iw).attr("y", y(v) - 5).attr("text-anchor", "end")
        .attr("fill", INK_SOFT).attr("font-size", 11).text(label);
    };
    if (data.minimum !== null) {
      g.append("rect").attr("x", 0).attr("width", iw).attr("y", y(data.minimum))
        .attr("height", Math.max(0, y(y.domain()[0]) - y(data.minimum))).attr("fill", BAD).attr("opacity", 0.05);
      grens(data.minimum, `Minimumsaldo ${fmtEur(data.minimum)}`, BAD);
    }
    if (data.ondergrens < 0 && data.ondergrens >= y.domain()[0]) grens(data.ondergrens, `Kredietlimiet ${fmtEur(data.ondergrens)}`, MUTED);

    const lijn = d3.line<{ d: Date; v: number }>().x((p) => x(p.d)).y((p) => y(p.v)).curve(d3.curveStepAfter);
    g.append("path").datum(punten).attr("fill", "none").attr("stroke", LIJN).attr("stroke-width", 2).attr("d", lijn);

    // laagste punt, direct gelabeld
    const ld = new Date(data.laagste.datum + "T00:00:00");
    const lx = x(ld), ly = y(data.laagste.saldo);
    g.append("circle").attr("cx", lx).attr("cy", ly).attr("r", 4.5).attr("fill", LIJN)
      .attr("stroke", "#fff").attr("stroke-width", 2);
    // label boven of onder het punt: de kant die het verst van de minimumlijn ligt (geen botsing)
    const minY = data.minimum !== null ? y(data.minimum) : null;
    const onder = ly + 16, boven = ly - 10;
    const labelY = minY === null || ly + 16 > ih ? boven
      : Math.abs(onder - 4 - minY) > Math.abs(boven - 4 - minY) ? onder : boven;
    g.append("text").attr("x", Math.min(lx + 8, iw - 4)).attr("y", labelY).attr("text-anchor", lx > iw - 160 ? "end" : "start")
      .attr("fill", INK_SOFT).attr("font-size", 11.5).attr("font-weight", 600)
      .attr("paint-order", "stroke").attr("stroke", "#fff").attr("stroke-width", 4).attr("stroke-linejoin", "round")
      .text(`Laagste punt ${fmtEur(data.laagste.saldo)} · ${fmtDatum(ld)}`);

    // crosshair + tooltip
    const kruis = g.append("line").attr("y1", 0).attr("y2", ih).attr("stroke", AXIS).attr("opacity", 0);
    const stip = g.append("circle").attr("r", 4).attr("fill", LIJN).attr("stroke", "#fff").attr("stroke-width", 2).attr("opacity", 0);
    const bisect = d3.bisector((p: { d: Date }) => p.d).right;
    g.append("rect").attr("width", iw).attr("height", ih).attr("fill", "transparent")
      .on("mousemove", (e) => {
        const [mx] = d3.pointer(e);
        const datum = x.invert(mx);
        const p = punten[Math.max(0, bisect(punten, datum) - 1)];
        kruis.attr("x1", mx).attr("x2", mx).attr("opacity", 1);
        stip.attr("cx", mx).attr("cy", y(p.v)).attr("opacity", 1);
        const [px, py] = d3.pointer(e, ref.current);
        setTip({ html: `<b>${fmtDatum(datum)}</b><br/>Direct beschikbaar: ${fmtEur(p.v)}`, x: px, y: py });
      })
      .on("mouseleave", () => { kruis.attr("opacity", 0); stip.attr("opacity", 0); setTip({ html: "", x: 0, y: 0 }); });
  }, [data, w]);

  return (
    <div ref={ref} className="relative">
      <svg ref={svgRef} width={w} height={H} role="img" aria-label="Saldoverloop direct beschikbaar" />
      <Tooltip {...tip} />
    </div>
  );
}

// --------------------------------------------------------------------------- //
// Meerdere reeksen over maanden (één as), met referentielijnen en crosshair
// --------------------------------------------------------------------------- //
/** Vaste categorische volgorde (gevalideerd palet, zie index.css --viz-*); nooit doorrotëren. */
export const REEKS_KLEUREN = ["#2a78d6", "#1baf7a", "#eda100", "#4a3aa7"];

export interface Reeks { naam: string; kort?: string; kleur: string; punten: { x: string; y: number | null }[] }

export function MultiLineChart({ reeksen, referenties = [], format = fmtEur, as = fmtK, hoogte = 260 }: {
  reeksen: Reeks[]; referenties?: { y: number; label: string }[]; format?: (n: number) => string;
  as?: (n: number) => string; hoogte?: number }) {
  const { ref, w } = useSize<HTMLDivElement>();
  const svgRef = useRef<SVGSVGElement>(null);
  const [tip, setTip] = useState({ html: "", x: 0, y: 0 });
  const m = { t: 14, r: 120, b: 26, l: 58 };

  useEffect(() => {
    const svg = d3.select(svgRef.current);
    svg.selectAll("*").remove();
    const xs = Array.from(new Set(reeksen.flatMap((r) => r.punten.map((p) => p.x)))).sort();
    const ys = reeksen.flatMap((r) => r.punten.map((p) => p.y)).filter((v): v is number => v !== null)
      .concat(referenties.map((r) => r.y));
    if (!xs.length || !ys.length || w < 120) return;
    const iw = w - m.l - m.r, ih = hoogte - m.t - m.b;
    const x = d3.scalePoint<string>().domain(xs).range([0, iw]).padding(0.2);
    const lo = Math.min(...ys), hi = Math.max(...ys);
    const y = d3.scaleLinear().domain([Math.min(0, lo), hi + (hi - Math.min(0, lo)) * 0.05]).nice().range([ih, 0]);
    const g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    g.append("g").call(d3.axisLeft(y).ticks(5).tickFormat((d) => as(+d)).tickSize(-iw))
      .call((s) => s.select(".domain").remove())
      .call((s) => s.selectAll(".tick line").attr("stroke", GRID))
      .call((s) => s.selectAll("text").attr("fill", MUTED).attr("font-size", 11));
    const stap = Math.ceil(xs.length / Math.max(1, Math.floor(iw / 60)));
    g.append("g").attr("transform", `translate(0,${ih})`)
      .call(d3.axisBottom(x).tickValues(xs.filter((_, i) => i % stap === 0)).tickSize(0).tickPadding(8)
        .tickFormat((d) => { const [j, mm] = String(d).split("-"); return `${["jan","feb","mrt","apr","mei","jun","jul","aug","sep","okt","nov","dec"][Number(mm) - 1]} ${j.slice(2)}`; }))
      .call((s) => s.select(".domain").attr("stroke", AXIS))
      .call((s) => s.selectAll("text").attr("fill", INK_SOFT).attr("font-size", 11));
    referenties.forEach((r) => {
      g.append("line").attr("x1", 0).attr("x2", iw).attr("y1", y(r.y)).attr("y2", y(r.y))
        .attr("stroke", BAD).attr("stroke-width", 1.25).attr("stroke-dasharray", "4 4");
      g.append("text").attr("x", 4).attr("y", y(r.y) - 5).attr("fill", INK_SOFT).attr("font-size", 11)
        .attr("paint-order", "stroke").attr("stroke", "#fff").attr("stroke-width", 4).text(r.label);
    });
    const lijn = d3.line<{ x: string; y: number | null }>().defined((p) => p.y !== null)
      .x((p) => x(p.x)!).y((p) => y(p.y!)).curve(d3.curveMonotoneX);
    // directe labels aan het lijneinde, uit elkaar geschoven bij botsing
    const eindes = reeksen.map((r) => { const l = [...r.punten].reverse().find((p) => p.y !== null); return { r, y: l ? y(l.y!) : 0 }; })
      .sort((a, b) => a.y - b.y);
    for (let i = 1; i < eindes.length; i++) if (eindes[i].y - eindes[i - 1].y < 14) eindes[i].y = eindes[i - 1].y + 14;
    reeksen.forEach((r) => {
      g.append("path").datum(r.punten).attr("fill", "none").attr("stroke", r.kleur).attr("stroke-width", 2).attr("d", lijn);
    });
    eindes.forEach(({ r, y: ly }) => g.append("text").attr("x", iw + 8).attr("y", ly + 4).attr("fill", INK_SOFT)
      .attr("font-size", 11.5).attr("font-weight", 600).text(r.kort ?? (r.naam.length > 16 ? r.naam.slice(0, 15) + "…" : r.naam)));

    const kruis = g.append("line").attr("y1", 0).attr("y2", ih).attr("stroke", AXIS).attr("opacity", 0);
    const stippen = reeksen.map((r) => g.append("circle").attr("r", 4).attr("fill", r.kleur).attr("stroke", "#fff").attr("stroke-width", 2).attr("opacity", 0));
    g.append("rect").attr("width", iw).attr("height", ih).attr("fill", "transparent")
      .on("mousemove", (e) => {
        const [mx] = d3.pointer(e);
        const i = Math.max(0, Math.min(xs.length - 1, Math.round((mx - x(xs[0])!) / (x.step() || 1))));
        const px = x(xs[i])!;
        kruis.attr("x1", px).attr("x2", px).attr("opacity", 1);
        const regels = reeksen.map((r, k) => {
          const p = r.punten.find((q) => q.x === xs[i]);
          if (p && p.y !== null) stippen[k].attr("cx", px).attr("cy", y(p.y)).attr("opacity", 1); else stippen[k].attr("opacity", 0);
          return `<span style="color:${r.kleur}">●</span> ${r.naam}: ${p && p.y !== null ? format(p.y) : "–"}`;
        });
        const [tx, ty] = d3.pointer(e, ref.current);
        setTip({ html: `<b>${xs[i]}</b><br/>${regels.join("<br/>")}`, x: tx, y: ty });
      })
      .on("mouseleave", () => { kruis.attr("opacity", 0); stippen.forEach((s) => s.attr("opacity", 0)); setTip({ html: "", x: 0, y: 0 }); });
  }, [reeksen, referenties, w]);

  return (
    <div ref={ref} className="relative">
      <svg ref={svgRef} width={w} height={hoogte} role="img" aria-label={reeksen.map((r) => r.naam).join(" vs ")} />
      {reeksen.length > 1 && (
        <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
          {reeksen.map((r) => (
            <span key={r.naam} className="inline-flex items-center gap-1.5 text-[12px] text-ink-soft">
              <span className="inline-block h-0.5 w-4 rounded" style={{ background: r.kleur }} />{r.naam}
            </span>
          ))}
        </div>
      )}
      <Tooltip {...tip} />
    </div>
  );
}
