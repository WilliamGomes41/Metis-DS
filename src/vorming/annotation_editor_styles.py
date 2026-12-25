"""Inline styles shared by the human annotation editor and selection overview."""

EDITOR_STYLE = '''<style>
#nox-command { flex: 1 1 9rem; min-width: 0; font-size: 1rem; }
#annotation-saved-list li[data-nox-current] { outline: 2px solid var(--paars); outline-offset: -2px; background: var(--surface-soft); }
.annotation-workspace-intro{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:.25rem 1.5rem;align-items:center}
.annotation-workspace-intro h1{font-size:1.5rem;margin:0;grid-column:1;grid-row:1}
.annotation-workspace-intro h2{color:var(--text);font-size:1.125rem;margin:0;grid-column:1;grid-row:2;overflow-wrap:anywhere}
.annotation-workspace-intro>p{margin:0;color:var(--muted);font-size:.875rem;grid-column:2}
.annotation-workspace-intro>p[data-working-revision]{grid-row:1}
.annotation-workspace-intro>p:has(a){grid-row:2}
.annotation-workspace-intro .ko-route{grid-column:1/-1;margin:.75rem 0 0}
.annotation-workspace-intro .ko-route-next{font-size:.875rem;color:var(--muted)}
.annotation-instruction{margin:0 0 .75rem;color:var(--muted);font-size:.875rem;line-height:1.6}
.annotation-instruction summary{min-height:2.75rem;align-content:center;cursor:pointer;width:fit-content}
.annotation-instruction summary:focus-visible{outline:2px solid var(--paars);outline-offset:2px}
.annotation-instruction p{max-width:75ch;margin:.25rem 0 1rem}
@media(max-width:800px){.annotation-workspace-intro{display:block}.annotation-workspace-intro h2{margin:.5rem 0}.annotation-workspace-intro>p{display:inline-block;margin:0 .75rem .25rem 0}}
#annotation-saved{margin:1.25rem -1.25rem -1.25rem;padding:1rem 1.25rem 1.25rem;background:var(--surface-soft);border-top:1px solid var(--line);border-radius:0 0 12px 12px}
#annotation-source-search{display:flex;align-items:center;gap:.45rem;flex-wrap:wrap;margin:.25rem 0}
#annotation-source-search input{flex:1 1 9rem;min-width:0;width:10rem}
#annotation-search-results{max-height:12rem;overflow:auto;overflow-wrap:anywhere;width:100%;margin:0}
#annotation-search-results:empty,#annotation-search-status:empty,#annotation-window-status:empty,#annotation-saved-feedback:empty{display:none}
#annotation-source-before,#annotation-source-after{margin:.5rem 1rem}
#annotation-controls #annotation-saved-heading{font-size:1rem;color:var(--text);margin:0}
#annotation-controls #annotation-saved-summary{margin:.25rem 0 .5rem;font-size:.8125rem;color:var(--muted)}
#annotation-saved-list{list-style:none;padding:0;margin:0;max-height:18rem;overflow:auto;scroll-padding:.25rem}
#annotation-saved-list li{margin:0;padding:.25rem 0 .75rem;border-bottom:1px solid var(--line);overflow-wrap:anywhere}
#annotation-order-label:not([hidden]){display:flex;flex-wrap:wrap;align-items:center;gap:.5rem;margin-bottom:.75rem}
#annotation-order{min-height:2.75rem;font:inherit}
#annotation-saved-list h3{margin:.5rem 0 0;font-size:1rem}
#annotation-document-check-sidebar div.annotation-check-saved #annotation-saved-list{max-height:none;overflow:visible}
#annotation-saved-list li:has(details){display:flex;flex-wrap:wrap;align-items:center;gap:.25rem .75rem}
#annotation-saved-list li>details{flex-basis:100%;min-width:0}
#annotation-saved-list .remove-card{font:inherit;background:transparent;color:var(--paars);border:0;cursor:pointer;min-height:2.75rem;display:flex;align-items:center;gap:.35rem}
#annotation-saved-list .remove-card:disabled{color:var(--muted);cursor:default}
#annotation-saved-list dt{font-weight:600}
#annotation-saved-list small{display:block;color:var(--muted)}
#annotation-saved-list summary:focus-visible{outline:2px solid var(--paars);outline-offset:-2px}
#annotation-saved-list li>details{order:-1}
#annotation-saved-list summary{cursor:pointer;min-height:2.75rem;padding-block:.5rem}
#annotation-saved-list dd{margin:0 0 .75rem;white-space:pre-wrap}
#annotation-saved-list li:last-child{border-bottom:0}
#annotation-saved-list a{display:block;min-height:2.75rem;align-content:center;line-height:1.45;font-size:.9375rem;text-decoration:none;text-underline-offset:.2em}
#annotation-saved-list a:hover{text-decoration:underline}
#annotation-saved-list a[aria-current]{font-weight:700;text-decoration:underline}
#annotation-saved-list a:focus-visible{outline:2px solid var(--paars);outline-offset:2px}
#annotation-saved-list a[aria-disabled=true]{opacity:.65}
.annotation-saved-status,.annotation-saved-detail{display:block;font-size:.8125rem;line-height:1.5}
.annotation-saved-status{font-weight:600}.annotation-saved-detail{color:var(--muted)}
.annotation-task-actions:not(:has(:not([hidden]))){display:none}
#annotation-controls>h2:first-child{font-size:1.125rem;color:var(--text);margin-bottom:.75rem}
#annotation-controls #annotation-simple-heading{margin:1rem 0 .5rem;font-size:1rem}
#annotation-question{min-width:0;margin:0;padding:0;border:0}
#annotation-question legend{padding:0;font-size:1rem;font-weight:600;margin-bottom:.5rem}
#annotation-question label{box-sizing:border-box;display:flex;gap:.75rem;align-items:flex-start;min-height:44px;padding:.625rem .75rem;margin:0 0 .375rem;border:1px solid var(--border,#cadce5);border-radius:8px;cursor:pointer;font-size:.9375rem;font-weight:400;line-height:1.35;color:var(--muted)}
#annotation-question strong{display:block;color:var(--text);font-size:1rem}
#annotation-question input{flex:none;width:1.125rem;height:1.125rem;margin:.125rem 0 0;accent-color:var(--paars)}
#annotation-question label:has(:checked){border-color:var(--paars);background:var(--surface-soft)}
#annotation-question label:has(:focus-visible){outline:2px solid var(--paars);outline-offset:2px}
#annotation-question-help{margin:.5rem 0 0;font-size:.9375rem;line-height:1.5}
#annotation-question label:has(input:focus-visible) input{outline:none}
#annotation-simple-rows .annotation-search{margin:1rem 0 0}
.annotation-search button{min-height:44px;max-width:100%;text-align:left;white-space:normal}
[data-guided-card] .annotation-line select{display:block;max-width:100%;width:100%;min-height:44px;margin-top:.35rem}
[data-guided-card] .annotation-sign{min-width:44px;min-height:44px}
[data-guided-card] #annotation-simple-rows:empty{display:none}
@media(max-width:800px){
body:has([data-guided-card]) .care-companion:not([data-open="1"]):not([data-position="fixed"],[data-position="follow"]){bottom:auto;top:.5rem;right:.125rem}
body:has([data-guided-card]) .care-companion:not([data-open="1"]):not([data-position="fixed"],[data-position="follow"]) .care-toggle{width:44px;height:44px}
.annotation-workplace:has([data-guided-card]) .annotation-contents-head{margin-inline-end:1rem}
#annotation-controls:has([data-guided-card]){padding-right:max(1.25rem,calc(48px - (100vw - 100%) / 2))}
[data-guided-card] .annotation-task-actions{flex-wrap:wrap}
[data-guided-card] :is(button,a,summary){scroll-margin-block:5rem 7rem}
}
#annotation-question-help:empty{display:none}
#annotation-status:empty{display:none}
#annotation-document-check-host:not(:empty){margin-block:1rem}
#annotation-document-check-feedback:empty{display:none}
.annotation-document-check{border-block:1px solid var(--line);padding-block:.75rem}
.annotation-document-check h2{margin:0 0 .5rem}
.annotation-document-check h2:focus-visible{outline:2px solid var(--paars);outline-offset:3px}
.annotation-document-check li{overflow-wrap:anywhere}
.annotation-document-check form{display:inline-block;margin:.25rem .5rem .25rem 0}
.annotation-workplace{display:grid;grid-template-columns:minmax(0,1.8fr) minmax(19rem,1fr);gap:1.5rem;align-items:start}
.annotation-contents{min-width:0;border:1px solid var(--line);border-radius:12px;background:var(--surface-soft);padding:.75rem}
.annotation-contents h2{font-size:1rem;color:var(--text);margin:0 0 .25rem}
.annotation-contents ul{list-style:none;margin:0;padding:.25rem;max-height:8.25rem;overflow:auto;scroll-padding:.25rem}
.annotation-workplace .annotation-contents li{margin:0;padding-inline-start:calc(var(--contents-indent) * .65rem)}
.annotation-contents a{display:block;align-content:center;min-height:2.75rem;padding:.25rem .375rem;line-height:1.35;text-decoration:none;color:var(--text)}
.annotation-contents a:hover{text-decoration:underline;text-underline-offset:.2em}
.annotation-contents a:focus-visible{outline:2px solid var(--paars);outline-offset:1px}
#annotation-coverage-status:empty{display:none}
.annotation-contents [data-coverage-form]{margin:.15rem 0 .5rem}
.annotation-contents [data-coverage-form] button{display:block;min-height:2.75rem;width:100%;padding:.25rem .375rem;
  background:var(--wit);border:1px solid var(--line);border-radius:6px;cursor:pointer;
  text-align:start;color:var(--paars);font:inherit;font-size:.8125rem;white-space:normal}
.annotation-contents [data-coverage-form] button:hover{background:var(--water-soft)}
.annotation-contents [data-coverage-form] button:focus-visible{outline:2px solid var(--paars);outline-offset:1px}
.annotation-contents li:has(.annotation-section-status){padding-block:.25rem;border-bottom:1px solid var(--line)}
.annotation-section-status{display:block;padding-inline:.375rem;color:var(--muted);font-size:.8125rem}
.annotation-section-status[data-section-status=checked]{color:var(--text);font-weight:600}

@media(min-width:1081px){
  .annotation-workplace:has(.annotation-contents){grid-template-columns:minmax(10rem, .65fr) minmax(0, 1.8fr) minmax(19rem, 1fr)}
  .annotation-contents{position:sticky;top:1rem}
  .annotation-contents ul{max-height:calc(var(--annotation-pane-height,100dvh - 2rem) - 3rem)}
}
@media(max-width:1080px){.annotation-contents{grid-column:1/-1}}
#annotation-editor-inputs{min-width:0;margin:0;padding:0;border:0}::highlight(annotation-origin){background-color:var(--water-soft);color:var(--text)}
::highlight(nox-candidate){background-color:var(--water-soft);color:var(--text);text-decoration:underline double var(--paars)}
.annotation-document{position:relative;min-width:0;background:var(--wit);border:1px solid var(--line);border-radius:12px;max-height:var(--annotation-pane-height,calc(100dvh - 8rem));overflow:auto;overflow-anchor:none}
@media(min-width:801px){.annotation-document{overscroll-behavior-y:contain}}
.annotation-document-tools{position:sticky;top:0;z-index:1;display:flex;flex-wrap:wrap;align-items:center;gap:.5rem .75rem;padding:.75rem 1.5rem;background:var(--wit);border-bottom:1px solid var(--line)}
.annotation-document-tools label{margin:0 0 0 auto!important}.annotation-document-tools select{width:auto;max-width:10rem}
#annotation-window-status{margin:.5rem 1rem;color:var(--muted)}
@media(max-width:800px){
  .annotation-document-tools{padding:.75rem 3.25rem .75rem 1rem}
  .annotation-document-tools>strong,#annotation-source-search,#annotation-source-search label{flex:1 0 100%}
  .annotation-document-tools label{margin:0!important}
  #annotation-search-results{max-height:min(8rem,18dvh)}
}
.annotation-page{max-width:76ch;margin:0 auto;padding:2rem 2.25rem;border-bottom:1px solid var(--line)}
.annotation-page-label,.annotation-page-number{font-size:.84rem;color:var(--muted)}.annotation-page-label{margin:0 0 1.75rem}.annotation-page-number{text-align:right;margin:1rem 0 0}
.annotation-document-heading{color:var(--paars);line-height:1.35;margin:2rem 0 .65rem}.annotation-page>.annotation-document-heading:first-of-type{margin-top:0}
.annotation-paragraph,.annotation-list-item{font-size:1rem;line-height:1.75;margin:.25rem 0 1.15rem;overflow-wrap:anywhere}.annotation-list-item{padding-left:1.25rem;text-indent:-1rem;margin-bottom:.45rem}
.annotation-source-text{border-radius:2px;cursor:text;scroll-margin-top:5rem}.annotation-source-text:focus-visible{outline:2px solid var(--paars);outline-offset:3px}.annotation-source-text mark{color:inherit;background:var(--water-soft);border-radius:2px}.annotation-source-text mark[data-current][data-role=core]{background:color-mix(in srgb,var(--paars) 25%,var(--wit))}.annotation-source-text mark[data-current]:not([data-role]){background:var(--surface-soft)}.annotation-source-text mark[data-annotation]{cursor:pointer}.annotation-source-text mark[data-proposal]{background:none;outline:2px dashed var(--paars);outline-offset:1px;-webkit-box-decoration-break:clone;box-decoration-break:clone}
/* #1123: the open object's passages show their role; the card's row names carry the same mark. */
.annotation-source-text mark[data-current][data-role=belongs]{background:color-mix(in srgb,var(--water) 30%,var(--wit));text-decoration:underline dotted 2px var(--water);text-underline-offset:3px}.annotation-source-text mark[data-current][data-role=evidence]{background:none;text-decoration:underline solid 3px var(--paars);text-underline-offset:3px}
#annotation-simple-rows dt:is([data-row=core],[data-related],[data-row=evidence],[data-row=certainty]) .annotation-row-name::before{content:'';display:inline-block;width:1.1em;height:.75em;margin-right:.4em;border-radius:2px;vertical-align:baseline}#annotation-simple-rows dt[data-row=core] .annotation-row-name::before{background:color-mix(in srgb,var(--paars) 25%,var(--wit))}#annotation-simple-rows dt[data-related] .annotation-row-name::before{background:color-mix(in srgb,var(--water) 30%,var(--wit));border-bottom:2px dotted var(--water)}#annotation-simple-rows dt:is([data-row=evidence],[data-row=certainty]) .annotation-row-name::before{background:none;border-bottom:3px solid var(--paars);border-radius:0}
.annotation-toc{padding:1rem 1.5rem;border-bottom:1px solid var(--line)}.annotation-toc>summary{font-weight:700;color:var(--paars);cursor:pointer}.annotation-toc .annotation-page{padding-inline:.75rem}.annotation-toc-row{line-height:1.6;margin:.35rem 0;overflow-wrap:anywhere}
.annotation-workplace aside{align-self:start;position:sticky;top:1rem;max-height:var(--annotation-pane-height,90dvh);overflow:auto;min-width:0;background:var(--wit);border:1px solid var(--line);border-radius:12px;padding:1.25rem}.annotation-workplace aside h2{color:var(--paars)}.annotation-workplace label{display:block;margin-top:1rem}.annotation-workplace select{max-width:100%}.annotation-workplace .btn-secondary{min-height:2.75rem;white-space:normal}.annotation-workplace li{overflow-wrap:anywhere;margin-block:1rem}.annotation-workplace .actions{display:flex;flex-wrap:wrap;gap:.75rem}.annotation-workplace [hidden]{display:none!important}.annotation-workplace ::selection{background:var(--water-soft)}#annotation-controls{scroll-margin-top:6rem}.annotation-mobile-nav{display:none}
@media(max-width:800px){.annotation-mobile-nav{display:flex;flex-wrap:wrap;gap:.75rem;margin-block:1rem;background:var(--wit);padding:.75rem;border:1px solid var(--line);border-radius:12px}.annotation-workplace{grid-template-columns:1fr}.annotation-document{max-height:65vh}.annotation-page{padding:1.25rem}.annotation-workplace aside{position:static;max-height:none}}
#annotation-controls h2{font-size:1.3rem;margin:0 0 1rem}#annotation-controls h3{font-size:1.1rem;line-height:1.4;margin:1.5rem 0 .5rem}#annotation-controls p{line-height:1.5;overflow-wrap:anywhere}#annotation-status{margin:.75rem 0;color:var(--muted);font-size:.9rem;min-height:1.5em}#annotation-controls details{margin-block:1rem}#annotation-controls summary{cursor:pointer;min-height:2.75rem;display:list-item;align-content:center}.annotation-task-actions{position:sticky;bottom:0;display:flex;flex-wrap:wrap;align-items:center;gap:.5rem;background:var(--wit);padding-block:1rem;border-top:1px solid var(--line);z-index:2}.annotation-task-actions .btn-primary{flex:1;min-height:2.75rem;height:2.75rem;margin:0;white-space:nowrap}.annotation-task-actions .btn-secondary{flex:0 1 auto}.annotation-application-actions{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem;margin:.25rem 0 .75rem}.annotation-application-actions p{flex:1 1 100%;margin:0;color:var(--muted)}.annotation-application-actions .btn-secondary{min-height:2.75rem}.annotation-task-actions .annotation-icon-action{flex:0 0 auto;align-self:center;width:2.75rem;height:2.75rem;min-height:2.75rem;padding:0}.annotation-icon-action svg{width:1.375rem;height:1.375rem;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}.annotation-icon-action:hover{background:color-mix(in srgb,var(--paars) 10%,var(--wit))}.annotation-task-actions .annotation-discard{border-color:var(--rood);color:var(--rood)}.annotation-task-actions .annotation-discard:hover{background:color-mix(in srgb,var(--rood) 8%,var(--wit))}.annotation-discard-confirm{flex:1 1 100%;display:flex;flex-wrap:wrap;align-items:center;gap:.5rem}.annotation-discard-confirm[hidden]{display:none}.annotation-discard-confirm p{flex:1 1 100%;margin:0;font-weight:600}#annotation-simple-rows dt{font-weight:600;margin-top:1.25rem;display:flex;align-items:center;justify-content:space-between;gap:.75rem;min-height:2.25rem}#annotation-simple-rows dd{margin:.35rem 0 0;overflow-wrap:anywhere}#annotation-simple-rows dd p{margin:.35rem 0}#annotation-simple-rows dd>.btn-secondary{margin-top:.35rem}.annotation-hint{color:var(--muted)}.annotation-line{display:flex;gap:.75rem;align-items:flex-start;justify-content:space-between;margin:.35rem 0}.annotation-line p{margin:0!important;min-width:0}.annotation-line.annotation-proposal{padding:.5rem;margin-inline:calc(-.5rem - 1px);border:1px dashed var(--paars);border-radius:8px}.annotation-proposal-label{display:block;color:var(--muted);font-size:.9rem;margin-bottom:.15rem}.annotation-signs{flex:none;display:flex;gap:.5rem}.annotation-sign{flex:none;display:inline-grid;place-items:center;width:2.25rem;height:2.25rem;padding:0;border:1px solid var(--paars);border-radius:8px;background:var(--wit);color:var(--paars);font:inherit;font-weight:700;font-size:1.15rem;line-height:1;cursor:pointer}.annotation-sign:focus-visible{outline:2px solid var(--paars);outline-offset:2px}@media(pointer:coarse){.annotation-sign{width:2.75rem;height:2.75rem}}.annotation-selection-menu{position:absolute;pointer-events:none;display:flex;flex-wrap:wrap;align-items:center;gap:.375rem;max-width:calc(100% - 1rem);padding:.375rem .5rem;background:var(--wit);border-radius:10px;box-shadow:0 4px 14px rgb(0 0 0/.14),0 1px 3px rgb(0 0 0/.1);text-indent:0;line-height:1.2;font-size:.95rem}.annotation-selection-menu[hidden]{display:none}
.annotation-application-choices{display:flex;flex:1 0 100%;flex-wrap:wrap;gap:.375rem}
.annotation-selection-menu button[aria-expanded=true]{background:var(--water-soft)}
#annotation-simple-rows .annotation-row-group{min-height:0;color:var(--paars)}
#annotation-simple-rows dt:is([data-row=population],[data-row=scope],[data-row=condition]){margin-top:.5rem}
.annotation-selection-menu button{min-height:2.25rem;padding:0 .75rem;border:1px solid var(--paars);border-radius:8px;background:var(--wit);color:var(--paars);font:inherit;font-weight:600;cursor:pointer;max-width:100%;white-space:normal;touch-action:manipulation;pointer-events:auto}.annotation-selection-menu button:hover{background:color-mix(in srgb,var(--paars) 10%,var(--wit))}.annotation-selection-menu button:active{opacity:.8}.annotation-selection-menu button:focus-visible{outline:2px solid var(--paars);outline-offset:2px}@media(pointer:coarse){.annotation-selection-menu button{min-height:2.75rem}}#annotation-simple-notes{padding-left:1.1rem;margin:.5rem 0}#annotation-simple-notes:empty,#annotation-simple-status:empty,#annotation-suggestion-note:empty{display:none}#annotation-simple-type{margin-top:1.25rem}#annotation-local-work{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}#annotation-controls button{touch-action:manipulation}#annotation-controls button:focus-visible,#annotation-controls summary:focus-visible{outline:2px solid var(--paars);outline-offset:3px}#annotation-controls button:active{opacity:.8}
@media(max-width:800px){.annotation-task-actions{padding-bottom:max(1rem,env(safe-area-inset-bottom))}#annotation-controls select{font-size:1rem}.annotation-document{max-height:60dvh}}
body:has([data-document-step]) .care-companion:not([data-open="1"]):not([data-position="fixed"]){bottom:auto;top:.5rem}
#annotation-document-fields .annotation-line:has(>p){display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:.5rem}
#annotation-document-fields .annotation-signs{display:flex;flex-direction:column;gap:.375rem}
#annotation-document-fields .annotation-line>p{margin:.25rem 0}
#annotation-document-context #annotation-document-next:disabled{background:var(--surface-soft);color:var(--muted);cursor:not-allowed}
#annotation-controls[data-document-step]{overflow:hidden;padding:0}
#annotation-controls[data-document-step] #annotation-document-context{margin:0;padding:0;border:0}
#annotation-controls[data-document-step] #annotation-document-fields>h2{margin-top:0}
#annotation-controls[data-document-step] #annotation-document-footer button{margin:0}
[data-document-step]>:not(#annotation-editor-inputs,#annotation-initializing),
[data-document-step] #annotation-editor-inputs>:not(#annotation-document-context),
[data-document-step] #annotation-document-context>summary,
#annotation-document-instructions:empty{display:none}
[data-document-step] .annotation-step-body{display:flex;flex-direction:column;max-height:calc(var(--annotation-pane-height,90dvh) - 2px)}
[data-document-step] #annotation-document-fields{overflow:auto;padding:1.25rem;scrollbar-gutter:stable}
#annotation-document-fields [data-document-field]{border-top:1px solid var(--line);margin-top:1rem;padding-top:1rem}
#annotation-document-fields [data-document-field]>.annotation-line:first-child{display:flex;justify-content:flex-start;flex-wrap:wrap;gap:.5rem}
#annotation-document-fields strong{flex:1 0 100%;font-size:1rem;color:var(--text)}
#annotation-document-fields [data-reviewed]:has([data-document-saved]) strong::after{content:" ✓";color:var(--muted)}
#annotation-document-context button,[data-document-add]{min-height:44px;min-width:44px;max-width:100%;white-space:normal}
#annotation-document-context .btn-secondary{color:var(--text);border-color:var(--line);background:var(--wit);font-size:.875rem;padding:.5rem .75rem}
#annotation-document-context .btn-secondary:is(:hover,[aria-pressed=true]):enabled{background:var(--water-soft)}
#annotation-document-context .annotation-absence:not([hidden]){display:flex;align-items:center;gap:.625rem;min-height:44px;margin:0;color:var(--text);font-size:.875rem;font-weight:400;cursor:pointer}
#annotation-document-context .annotation-absence:has(:disabled){cursor:default}
#annotation-document-context [data-document-absent]{appearance:auto;accent-color:var(--paars);width:1.125rem;height:1.125rem;flex:none;margin:0;cursor:inherit}
#annotation-document-context [data-document-absent]:focus-visible{outline:2px solid var(--paars);outline-offset:3px}
#annotation-document-context [data-document-search]{min-width:6rem}
#annotation-document-context .annotation-line p{min-width:0;overflow-wrap:anywhere}
#annotation-document-context a{display:inline-flex;align-items:center;min-height:44px}
#annotation-document-search,#annotation-document-next{width:100%}
#annotation-document-footer{flex:none;padding:.875rem 1.25rem;border-top:1px solid var(--line);background:var(--wit)}
#annotation-controls #annotation-document-feedback{font-size:.875rem;color:var(--muted);margin:0 0 .625rem}
@media(max-width:800px){
  [data-document-step] .annotation-step-body{max-height:90dvh}
  [data-document-step] #annotation-document-fields{padding:1rem;scrollbar-gutter:auto}
}
#annotation-controls.with-overview{padding:0;border:0;background:transparent;box-shadow:none;border-radius:0}
.with-overview .annotation-current-card,.with-overview #annotation-saved{padding:clamp(.875rem,2vw,1.25rem);background:var(--wit);border:1px solid var(--line);border-radius:12px;margin:0 0 1rem}
.with-overview #annotation-saved [role=group]:not([hidden]){display:flex;align-items:center;flex-wrap:wrap;gap:.25rem;margin-top:.75rem}
.with-overview #annotation-saved strong{flex-basis:100%;font-size:.875rem}
.with-overview #annotation-saved button,.with-overview #annotation-saved label:not([hidden]){font:inherit;font-size:.875rem;color:var(--text);cursor:pointer;min-height:44px;padding:.375rem .5rem;background:transparent;border:1px solid transparent;border-radius:.5rem;margin:0}
.with-overview #annotation-saved label:not([hidden]){display:flex;align-items:center;gap:.375rem}
.with-overview #annotation-open-only{width:1rem;height:1rem}
.with-overview #annotation-saved button:enabled:hover{background:var(--surface-soft)}
.with-overview #annotation-saved button[aria-pressed=true]{border-color:var(--paars);color:var(--paars);background:var(--surface-soft);font-weight:600}
.with-overview #annotation-saved button:disabled{opacity:.55;cursor:default}
.with-overview #annotation-pages{justify-content:space-between;font-size:.875rem}
.with-overview #annotation-saved-list li{position:relative;padding:.5rem .125rem}
.with-overview #annotation-saved-list a::after{content:'';position:absolute;inset:0}
.with-overview .annotation-saved-status{float:right;margin-left:.5rem;font-weight:500}
.with-overview #annotation-document-check-host button{max-width:100%;white-space:normal;height:auto;min-height:44px}
@media(max-width:800px){
  body:has(.with-overview) .care-companion:not([data-open="1"]):not([data-position="fixed"]){bottom:auto;top:.5rem}
  .with-overview #annotation-saved #annotation-filters button{padding-inline:.25rem;font-size:.8125rem}
}
</style>'''
