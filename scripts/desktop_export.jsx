#target photoshop
#include "json.jsxinc"
#include "lettering_styles.jsxinc"
#include "dialogue_policy.jsxinc"
#include "core.jsxinc"
#include "chapter_export.jsxinc"

(function () {
    var jobPath = $.global.MMT_DESKTOP_REQUEST, responsePath = $.global.MMT_DESKTOP_RESPONSE;
    $.global.MMT_DESKTOP_REQUEST = $.global.MMT_DESKTOP_RESPONSE = null;
    if (!jobPath || !responsePath) throw Error('Thiếu yêu cầu xuất Desktop.');
    var root = new File($.fileName).parent.parent;
    var previous = app.documents.length ? app.activeDocument : null;
    var ruler = app.preferences.rulerUnits, type = app.preferences.typeUnits, dialogs = app.displayDialogs;
    var doc = null, stage = null, response, job;
    function active() {
        if ((new File(job.cancel)).exists) return false;
        if (job.attempt_cancel && (new File(job.attempt_cancel)).exists) return false;
        return true;
    }
    function rpc(payload) {
        payload.ui_version = MTA.uiVersion;
        payload.worker_scope = job.project;
        return MTA.request(root, payload, active, false);
    }
    try {
        job = MJSON.parse(MTA.read(new File(jobPath)));
        if (!active()) throw Error('Đã hủy trước khi xuất.');
        var render = job.render;
        if(job.draft_dir){
            response={ok:true,result:MTAChapterExport.savedDraft(job,render,rpc,active)};
            return;
        }
        var request = {operation:'translation_output_inspect', project:job.project, run_id:job.run_id,
            page_id:job.page_id, input:job.input, render:render, editable_only:true, include_mapping:true};
        var receipt = rpc(request);
        if (receipt.state === 'ready') {
            var page = receipt.page, issue = MTAChapterExport.mappingIssue(page);
            if (issue || page.page_id !== job.page_id || page.integrity_revision !== receipt.mapping_revision)
                throw Error(issue || 'Mapping của trang đã thay đổi.');
            var input = new File(job.input), manifest = new File(page.manifest);
            for (var i=0; i<app.documents.length; i++) {
                var path = null;
                try { path = app.documents[i].fullName.fsName; } catch (_) {}
                if (path === input.fsName) throw Error('Trang nguồn đang mở trong Photoshop. Hãy đóng trang nguồn trước khi xuất.');
            }
            app.preferences.rulerUnits = Units.PIXELS;
            app.preferences.typeUnits = TypeUnits.PIXELS;
            app.displayDialogs = DialogModes.NO;
            doc = app.open(input);
            var data = MJSON.parse(MTA.read(manifest));
            MTA.validateManifest(data, doc.width.as('px'), doc.height.as('px'));
            stage = MTA.mkdir((new File(job.project)).parent.fsName + '/.mmt-export-' + MTA.unique());
            if (!page.source_jpeg && !page.source_snapshot) {
                var snapshot = MTA.snapshot(doc, stage);
                rpc({operation:'translation_verify_page',project:job.project,manifest:page.manifest,snapshot:snapshot.fsName});
                snapshot.remove();
            }
            var fonts = [];
            for (var j=0; j<app.fonts.length; j++) fonts.push(app.fonts[j].postScriptName);
            var typography = render.typography;
            for (var role in typography.fonts) {
                var found = false;
                for (var k=0; k<fonts.length; k++) if (fonts[k] === typography.fonts[role]) { found=true; break; }
                if (!found) throw Error('Thiếu font: ' + typography.fonts[role]);
            }
            if (typography.styleProfile) {
                var missing = MTAStyles.missingFonts(typography.styleProfile, fonts);
                if (missing.length) throw Error('Thiếu font: ' + missing.join(', '));
            }
            var state = {doc:doc,data:data,mapping:page.mapping,reviewLines:[],chapterStage:stage,
                chapterOutput:true,chapterIntegrity:true,allowHiddenDraft:job.allow_hidden_draft===true,
                draft:true,draftReview:page.review,timings:{}};
            var exports = {pdfLayers:true,psd:false,pdf:false};
            for (var f=0;f<render.formats.length;f++) exports[render.formats[f]]=true;
            MTAChapterExport.build(state,false,true,false,{
                exports:exports,alreadyClean:render.alreadyClean,color:render.color,outputFolder:stage,
                tick:active,cancelled:function(){return !active();},
                typography:function (d) {
                    var scale = Math.max(1,Math.min(d.width.as('px')/1008,d.height.as('px')/1440));
                    var config = MTA.letteringSizeOptions(typography, scale);
                    config.styleScale=scale;
                    return config;
                },
                prepareClean:function () {
                    if (render.alreadyClean) return {applied:[],skipped:[],overlay:null};
                    return rpc({operation:'run_engine',project:job.project,engine_id:render.engine.id,
                        engine_version:render.engine.version,manifest:page.manifest,mapping:page.mapping,
                        preview:false,preserve_manifest:true});
                }
            });
            if (!active()) throw Error('Đã hủy trước khi công bố trang.');
            var pubReq = {operation:'translation_output_publish', project:job.project, run_id:job.run_id,
                page_id:job.page_id, input:job.input, render:render, editable_only:true,
                stage:stage.fsName, revision:receipt.revision, native_verified:state.nativeVerified};
            if (state.hiddenReviewPublish) pubReq.allow_hidden_layers=true;
            receipt=rpc(pubReq);
            receipt.timings=state.timings;
        }
        if (receipt.state==='verified') {
            var cpReq = {operation:'translation_output_checkpoint', project:job.project, run_id:job.run_id,
                page_id:job.page_id, input:job.input, render:render, editable_only:true, revision:receipt.revision};
            receipt.checkpoint=rpc(cpReq).path;
        }
        response={ok:true,result:receipt};
    } catch (error) {
        response={ok:false,error:String(error.message||error)};
    } finally {
        try { if (doc) doc.close(SaveOptions.DONOTSAVECHANGES); } catch (_) {}
        MTAChapterExport.cleanupStage(stage);
        try { if (previous) app.activeDocument=previous; } catch (_) {}
        app.preferences.rulerUnits=ruler;
        app.preferences.typeUnits=type;
        app.displayDialogs=dialogs;
        MTA.writeCheckpoint(new File(responsePath), MJSON.stringify(response));
    }
}());
