import assert from "node:assert/strict";
import fs from "node:fs/promises";
import {
  EXTERNAL_CATEGORY_NODE_RADIUS,
  buildGraphIndex,
  calculateCategoryConnections,
  circularAngleDistance,
  collectDescendants,
  createCategoryDetailEdges,
  createCategoryDetailFrame,
  createCategoryDetailLayout,
  createOverviewLayout,
  findAncestorOfType,
} from "../knowledge-map-core.mjs";

const graph = JSON.parse(
  await fs.readFile(new URL("../public/api/v1/knowledge-graph.json", import.meta.url), "utf8"),
);
const indexHtml = await fs.readFile(
  new URL("../index.html", import.meta.url),
  "utf8",
);
const mapHtml = await fs.readFile(
  new URL("../knowledge-map.html", import.meta.url),
  "utf8",
);
const mapSource = await fs.readFile(
  new URL("../knowledge-map.js", import.meta.url),
  "utf8",
);
const styleSource = await fs.readFile(
  new URL("../style.css", import.meta.url),
  "utf8",
);

const index = buildGraphIndex(graph);
const connections = calculateCategoryConnections(index);
const layout = createOverviewLayout(index.categories, connections.scores);

assert.equal(index.categories.length, 10);
assert.equal(index.reports.length, graph.stats.reports);
assert.equal(index.conceptReports.size, graph.stats.concepts);
assert.equal(layout.positions.size, 10);
assert.ok(layout.hub);
assert.deepEqual(layout.positions.get(layout.hub.id), { x: 600, y: 410 });
assert.ok((connections.scores.get(layout.hub.id)?.crossLinks || 0) > 0);

for (const category of index.categories) {
  const descendants = collectDescendants(category.id, index);
  const reportCount = [...descendants]
    .map((id) => index.nodes.get(id))
    .filter((node) => node?.type === "report").length;
  assert.equal(reportCount, connections.scores.get(category.id).reports);
}

const detailFrame = createCategoryDetailFrame();
// The external circle must still have a gutter when enlarged by CSS.
const hoverScale = Number(styleSource.match(/transform: scale\(([^)]+)\)/)?.[1]);
assert.ok(hoverScale > 1);
const hoverRadius = EXTERNAL_CATEGORY_NODE_RADIUS * hoverScale;
for (const category of index.categories) {
  const { positions, externalCategories } = createCategoryDetailLayout(category, index, []);
  for (const external of externalCategories) {
    const { x, y } = positions.get(external.id);
    const clearance = Math.min(x, y, detailFrame.width - x, detailFrame.height - y);
    assert.ok(clearance >= hoverRadius + 20, `${external.label} needs room at every edge`);
  }
}

const selectedCategory = index.categoryByLabel.get("역사·문화");
const selectedDescendants = collectDescendants(selectedCategory.id, index);
const selectedReports = [...selectedDescendants]
  .map((id) => index.nodes.get(id))
  .filter((node) => node?.type === "report");
const targetReport = selectedReports.find((report) => index.reportConcepts.get(report.id)?.length);
assert.ok(targetReport);
const selectedMiddle = findAncestorOfType(targetReport.id, "middle", index);
assert.ok(selectedMiddle);
const collapsedLayout = createCategoryDetailLayout(selectedCategory, index, []);
assert.equal(collapsedLayout.layers.sub.length, 0);
assert.equal(collapsedLayout.layers.report.length, 0);
assert.equal(collapsedLayout.positions.has(targetReport.id), false);
const collapsedEdges = createCategoryDetailEdges(selectedCategory, index, collapsedLayout, selectedCategory);
assert.equal(collapsedEdges.length, collapsedLayout.layers.middle.length);
assert.ok(collapsedEdges.every((edge) => edge.kind === "hierarchy" && edge.source === selectedCategory.id));

const branch = collectDescendants(selectedMiddle.id, index);
const selectedConcepts = [
  ...new Set(selectedReports.filter((report) => branch.has(report.id))
    .flatMap((report) => index.reportConcepts.get(report.id) || [])),
]
  .map((id) => index.nodes.get(id))
  .filter(Boolean)
  .sort((left, right) => (right.report_count || 0) - (left.report_count || 0))
  .slice(0, 10);
const detailLayout = createCategoryDetailLayout(
  selectedCategory,
  index,
  selectedConcepts,
  { middleId: selectedMiddle.id },
);
const repeatedDetailLayout = createCategoryDetailLayout(
  selectedCategory,
  index,
  selectedConcepts,
  { middleId: selectedMiddle.id },
);
assert.deepEqual(
  new Set(detailLayout.layers.report.map((report) => report.id)),
  new Set(selectedReports.filter((report) => branch.has(report.id)).map((report) => report.id)),
);
assert.ok(detailLayout.layers.sub.every((node) => branch.has(node.id)));
for (const middle of detailLayout.layers.middle) {
  assert.deepEqual(detailLayout.positions.get(middle.id), collapsedLayout.positions.get(middle.id));
}
const secondMiddle = detailLayout.layers.middle.find((node) => node.id !== selectedMiddle.id);
const switchedLayout = createCategoryDetailLayout(selectedCategory, index, [], { middleId: secondMiddle.id });
assert.ok(switchedLayout.layers.report.length > 0);
assert.ok(switchedLayout.layers.report.every((report) => !branch.has(report.id)));

const branchEdges = createCategoryDetailEdges(selectedCategory, index, detailLayout, selectedMiddle);
assert.ok(branchEdges.every((edge) => edge.kind === "hierarchy"));
assert.ok(branchEdges.every((edge) => edge.target === selectedMiddle.id || branch.has(edge.target)));
const reportEdges = createCategoryDetailEdges(selectedCategory, index, detailLayout, targetReport);
assert.ok(reportEdges.some((edge) => edge.kind === "concept"));
assert.ok(reportEdges.every((edge) => edge.kind !== "concept" || edge.source === targetReport.id));
assert.ok(reportEdges.every((edge) => edge.kind !== "hierarchy" || edge.target === targetReport.id
  || edge.target === findAncestorOfType(targetReport.id, index.nodes.get(edge.target).type, index)?.id));
const focusConcept = index.nodes.get(reportEdges.find((edge) => edge.kind === "concept").target);
const conceptEdges = createCategoryDetailEdges(selectedCategory, index, detailLayout, focusConcept);
assert.ok(conceptEdges.some((edge) => edge.kind === "cross"));
assert.ok(conceptEdges.every((edge) => {
  if (edge.kind === "cross") return edge.source === focusConcept.id;
  if (edge.kind === "concept") return edge.target === focusConcept.id;
  return true;
}));
assert.deepEqual(
  [...detailLayout.positions.entries()],
  [...repeatedDetailLayout.positions.entries()],
);

for (const type of ["sub", "detail", "report"]) {
  for (const node of detailLayout.layers[type]) {
    const parentId = index.hierarchyParent.get(node.id);
    const nodeAngle = detailLayout.angles.get(node.id);
    const parentAngle = detailLayout.angles.get(parentId);
    if (Number.isFinite(parentAngle)) {
      assert.ok(
        circularAngleDistance(nodeAngle, parentAngle) < Math.PI / 2,
        `${node.label} should remain in its parent branch`,
      );
    }
  }
}

for (const concept of selectedConcepts) {
  assert.ok(detailLayout.positions.has(concept.id));
  assert.ok(detailLayout.conceptTargets.has(concept.id));
  assert.ok(
    circularAngleDistance(
      detailLayout.conceptAngles.get(concept.id),
      detailLayout.conceptTargets.get(concept.id),
    ) < Math.PI / 2,
    `${concept.label} should stay near its evidence-weighted target`,
  );
}

assert.match(indexHtml, /href="knowledge-map\.html"/);
assert.match(mapHtml, /id="knowledge-map"/);
assert.match(mapHtml, /type="module" src="knowledge-map\.js"/);
assert.match(mapHtml, /id="map-reset"/);
assert.match(mapHtml, /기본 대분류 지도로 돌아가기/);
assert.match(mapHtml, /외부 대분류/);
assert.match(mapHtml, /middle-symbol/);
assert.match(mapHtml, /sub-symbol/);
assert.match(mapHtml, /report-symbol/);
assert.doesNotMatch(mapHtml, /detail-symbol/);
assert.match(mapSource, /public\/api\/v1\/knowledge-graph\.json/);
assert.match(mapSource, /renderCategory/);
assert.match(mapSource, /createCategoryDetailLayout/);
assert.match(mapSource, /setAttribute\("viewBox", `0 0 \$\{frame\.width\} \$\{frame\.height\}`\)/);
assert.match(mapSource, /function appendNodeVisual/);
assert.match(mapSource, /function addContainedNodeLabel/);
assert.match(mapSource, /map-node-shape/);
assert.match(mapSource, /hierarchy-to-\$\{index\.nodes\.get\(target\)\.type\}/);
assert.match(mapSource, /createCategoryDetailEdges/);
assert.match(mapSource, /aria-expanded/);
assert.match(mapSource, /이 대분류의 전체 리포트/);
assert.match(mapSource, /\["middle", "sub"\]\.forEach/);
assert.doesNotMatch(mapSource, /\["middle", "sub", "detail"\]\.forEach/);
assert.match(mapSource, /data-report-id/);
assert.match(mapSource, /function resetMapState/);
assert.match(mapSource, /searchEl\.value = ""/);
assert.match(mapSource, /resetEl\.disabled = true/);
assert.doesNotMatch(mapSource, /className: "map-node-metric"/);
assert.match(styleSource, /\.middle-node \.map-node-shape/);
assert.match(styleSource, /\.sub-node \.map-node-shape/);
assert.match(styleSource, /\.detail-node \.map-node-shape/);
assert.match(styleSource, /\.report-node \.map-node-shape/);
assert.match(styleSource, /\.map-contained-label/);
assert.match(styleSource, /\.hierarchy-to-report/);

console.log("knowledge_map_test=ok");
