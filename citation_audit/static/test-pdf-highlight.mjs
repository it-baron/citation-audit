import assert from "node:assert/strict";
import { bboxRectangle, matchTextItems, normalizePassage } from "./pdf-highlight.mjs";

// REQ-001: Full passage matching preserves original character offsets.
const source = [{str: "An o\ufb03ce "}, {str: "routine is shared."}];
assert.equal(normalizePassage("o\ufb03ce\n routine"), "officeroutine");
assert.deepEqual(matchTextItems(source, "office routine"), [
  {index: 0, start: 3, end: 7}, {index: 1, start: 0, end: 7},
]);
assert.deepEqual(matchTextItems(source, "office practice"), []);
assert.deepEqual(matchTextItems([{str: "A repeated sentence. A repeated sentence."}], "A repeated sentence."), []);
assert.deepEqual(matchTextItems([{str: "abc"}], "abc"), []);
assert.deepEqual(matchTextItems([{str: "Knowledge"}, {str: "\n sharing"}], "Knowledge sharing"), [
  {index: 0, start: 0, end: 9}, {index: 1, start: 2, end: 9},
]);

// REQ-001: Top-left points map through the actual PDF viewport, including rotation.
const view = [10, 20, 610, 820];
const normal = {convertToViewportPoint: (x,y) => [x-10,820-y]};
assert.deepEqual(bboxRectangle([30,40,130,80],normal,view,{width:600,height:800}),[30,40,130,80]);
const rotated = {rotation:90,convertToViewportPoint: (x,y) => [y-20,x-10]};
assert.deepEqual(bboxRectangle([720,30,760,130],rotated,view,{width:600,height:800}),[720,30,760,130]);
assert.equal(bboxRectangle([60,80,260,160],normal,view,{width:1200,height:1600}),null);
const origin = [0,0,612,792];
const scale = {rotation:0,convertToViewportPoint: (x,y) => [x*2,(792-y)*2]};
assert.deepEqual(bboxRectangle([30,40,130,80],scale,origin),[60,80,260,160]);
const rotate90 = {rotation:90,convertToViewportPoint: (x,y) => [y,x]};
assert.deepEqual(bboxRectangle([597.102,100,610.052,169.244],rotate90,origin),[597.102,100,610.052,169.244]);
const rotate180 = {rotation:180,convertToViewportPoint: (x,y) => [612-x,y]};
assert.deepEqual(bboxRectangle([30,40,130,80],rotate180,origin),[30,40,130,80]);
const rotate270 = {rotation:270,convertToViewportPoint: (x,y) => [792-y,612-x]};
assert.deepEqual(bboxRectangle([30,40,130,80],rotate270,origin),[30,40,130,80]);
assert.equal(bboxRectangle([30,40,13,80],scale,origin),null);
assert.equal(bboxRectangle([-1,40,130,80],scale,origin),null);
assert.equal(bboxRectangle([30,40,900,80],scale,origin),null);
assert.equal(bboxRectangle(null,scale,origin),null);
assert.equal(bboxRectangle([30,40,130,80],scale,[50,50,562,742]),null);
console.log("PASS: exact/ambiguous/unmatched text, ligature offsets, Poppler rotation, crop rejection and invalid bounds");
