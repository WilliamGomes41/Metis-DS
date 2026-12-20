/* Builds one existing save command; durable validation stays in the kernel. */
export function setRangeTasks(range, codes, vocabulary) {
  range.tasks = [...new Set(codes)].sort();
  if (range.role === 'evidence')
    range.evidence_function = range.tasks.some(key => vocabulary[key].evidence_function === 'supported_by')
      ? 'supported_by' : 'explains';
}

export function bindRange(current, selected, options, contract) {
  if (!selected) throw new Error('Wijs eerst tekst in één bronblok aan.');
  const entry = JSON.parse(JSON.stringify(current));
  const role = options.role;
  const anchor = {block_id:selected.block_id,start:selected.start,end:selected.end};
  const added = {...anchor,quote:selected.quote,role,
    evidence_function:role === 'evidence' ? options.evidenceFunction : null};
  if (role !== 'core') added.relationship_id = 'link-v1:'+JSON.stringify([entry.annotation_id,role,anchor.block_id,anchor.start,anchor.end]);
  const field = !entry.disposition && contract.context_bindings[role];
  let fieldBinding = null;
  if (field) {
    const previous = entry.field_evidence[field];
    if (!previous) throw new Error('Het betekenisveld ontbreekt. Herlaad eerst de annotatie.');
    const same = previous.span && ['block_id','start','end'].every(key => previous.span[key] === anchor[key]);
    if (previous.core || previous.span && !same) fieldBinding = 'preserved';
    else {entry.field_evidence[field] = {span:anchor,missing_reason:null};fieldBinding = 'bound';}
  }
  // Keep the relationship identity even when two sublabels share a single source position.
  const existing = role !== 'core' && entry.ranges.find(item => item.role === role &&
    item.block_id === anchor.block_id && item.start === anchor.start && item.end === anchor.end);
  if (existing?.shared)
    throw new Error('Deze rol is al gedeeld. Ontkoppel de passage eerst op deze kaart om het label te wijzigen.');
  if (existing && Boolean(options.task) !== Boolean(existing.tasks))
    throw new Error('Deze passage is al gekoppeld. Verwijder eerst de eerdere koppeling om het label te wijzigen.');
  if (options.task) {
    setRangeTasks(existing || added, [...(existing?.tasks || []), options.task], options.vocabulary);
  }
  if (!options.task || !existing) entry.ranges.push(added);
  entry.pending_range = null;
  entry.status = 'draft';
  return {entry,field,fieldBinding};
}
