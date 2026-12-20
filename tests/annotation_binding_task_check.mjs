import assert from 'node:assert/strict';
import {bindRange,setRangeTasks} from '../src/vorming/human_annotation_binding.mjs';
const span={block_id:'condition',start:0,end:5};
const selected={...span,quote:'Alleen'};
const contract={context_bindings:{condition:'condition_span'}};
const initial={annotation_id:'annotation',ranges:[],status:'ready',
  pending_range:selected,field_evidence:{condition_span:{span:null,missing_reason:'uncertain'}}};
const options={role:'condition',evidenceFunction:null};
const snapshot=JSON.stringify(initial);
assert.throws(()=>bindRange(initial,null,options,contract),/Wijs eerst/);
const bound=bindRange(initial,selected,options,contract);
assert.equal(JSON.stringify(initial),snapshot,'local failure/success must not mutate the previous draft');
assert.deepEqual(bound.entry.field_evidence.condition_span,{span,missing_reason:null});
// #1060 deel 2: a linked range has no essential flag at all.
assert.equal('required_for_meaning' in bound.entry.ranges[0],false);
assert.equal(bound.entry.status,'draft');assert.equal(bound.entry.pending_range,null);
for(const previous of [{span:{...span,block_id:'other'},missing_reason:null},{core:true}]) {
  const current=structuredClone(initial);current.field_evidence.condition_span=previous;
  const result=bindRange(current,selected,options,contract);
  assert.deepEqual(result.entry.field_evidence.condition_span,previous);
  assert.equal(result.entry.ranges.length,1);assert.equal(result.fieldBinding,'preserved');
}

const vocabulary={K08:{evidence_function:'explains'},K10:{evidence_function:'supported_by'},
  K12:{evidence_function:'supported_by'},K13:{evidence_function:'supported_by'}};

// One position may support several finding functions without acquiring a new relationship ID.
const finding={...initial,object_type:'factual_finding',
  field_evidence:{factual_claim_span:{core:true},type_evidence_spans:{core:true}}};
const support={vocabulary,role:'evidence',evidenceFunction:'supported_by'};
const grade=bindRange(finding,selected,{...support,task:'K12'},contract).entry;
assert.deepEqual(grade.ranges,[{...selected,role:'evidence',evidence_function:'supported_by',
  relationship_id:'link-v1:["annotation","evidence","condition",0,5]',tasks:['K12']}]);
let labels=grade;
for(const task of ['K13','K10','K10'])
  labels=bindRange(labels,selected,{...support,task},contract).entry;
assert.deepEqual(grade.ranges[0].tasks,['K12']);
assert.deepEqual(labels.ranges,[{...grade.ranges[0],tasks:['K10','K12','K13']}]);
assert.deepEqual(labels.field_evidence,finding.field_evidence);
// A draft may carry an earlier finding label until corrected after switching to a recommendation.
const switched=bindRange({...grade,object_type:'recommendation'},selected,
  {role:'evidence',task:'K08',vocabulary},contract).entry;
const combined=switched.ranges[0];
assert.deepEqual(combined.tasks,['K08','K12']);
assert.equal(combined.evidence_function,'supported_by');
setRangeTasks(combined,['K08'],vocabulary);
assert.equal(combined.evidence_function,'explains');
assert.equal(combined.relationship_id,grade.ranges[0].relationship_id);
assert.deepEqual(grade.ranges[0].tasks,['K12']);
const criteria=bindRange(labels,selected,{role:'context',task:'K06'},contract).entry;
assert.deepEqual(criteria.ranges[1],{...selected,role:'context',tasks:['K06'],evidence_function:null,
  relationship_id:'link-v1:["annotation","context","condition",0,5]'});
assert.throws(()=>bindRange(criteria,selected,{role:'context'},contract),/al gekoppeld/);
const context=bindRange(finding,selected,{role:'context'},contract).entry;
assert.equal('tasks' in context.ranges[0],false);
assert.throws(()=>bindRange(context,selected,{role:'context',task:'K06'},contract),/al gekoppeld/);
const unlabelled=bindRange(initial,selected,support,contract).entry;
assert.equal('tasks' in unlabelled.ranges[0],false);
assert.throws(()=>bindRange(unlabelled,selected,{...support,task:'K12'},contract),/al gekoppeld/);

for(const codes of [['K08','K10'],['K10','K08']]) {
  let draft=bindRange(initial,selected,{...options,task:'K04',vocabulary},contract).entry;
  for(const task of [...codes,codes[0]]) {
    draft=bindRange(draft,selected,{role:'evidence',task,vocabulary},contract).entry;
  }
  assert.equal(draft.ranges.length,2);
  const [condition,evidence]=draft.ranges;
  assert.deepEqual(condition.tasks,['K04']);
  assert.notEqual(evidence.relationship_id,condition.relationship_id);
  assert.deepEqual(evidence.tasks,['K08','K10']);
  assert.equal(evidence.evidence_function,'supported_by');
  setRangeTasks(evidence,['K08'],vocabulary);
  assert.equal(evidence.evidence_function,'explains');
  assert.deepEqual(draft.field_evidence.condition_span,{span,missing_reason:null});
}

// Another role may reuse the same position, but cannot rewrite a shared role.
for (const original of [grade, unlabelled]) {
  const pinned=structuredClone(original);
  pinned.ranges[0].shared={annotation_id:'origin',revision:2,index:1};
  const before=structuredClone(pinned);
  for (const task of [undefined,'K10'])
    assert.throws(()=>bindRange(pinned,selected,{...support,task},contract),/al gedeeld/);
  const local=bindRange(pinned,selected,{role:'context',task:'K06'},contract).entry;
  assert.deepEqual(local.ranges[0],before.ranges[0]);
  assert.deepEqual(pinned,before);
}
