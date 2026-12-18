#target photoshop
#include "scripts/json.jsxinc"
#include "scripts/lettering_styles.jsxinc"
#include "scripts/style_manager.jsxinc"
#include "scripts/dialogue_policy.jsxinc"
#include "scripts/series_memory.jsxinc"
#include "scripts/reference_review.jsxinc"
#include "scripts/address_review.jsxinc"
#include "scripts/core.jsxinc"
#include "scripts/chapter_export.jsxinc"
#include "scripts/repair.jsxinc"
#include "scripts/redraw_tools.jsxinc"
#include "scripts/batch_editor.jsxinc"
/* Manga Typesetter — UI 1107-ui.7. File > Scripts > Browse. UTF-8. */
(function () {
    var root = new File($.fileName).parent;
    var supervisedPath=$.global.MTA_SUPERVISED_JOB || null, supervisedResult=$.global.MTA_SUPERVISED_RESULT || null;
    var supervisedScope=$.global.MTA_SUPERVISED_SCOPE || supervisedPath;
    var supervisedCursor=Number($.global.MTA_SUPERVISED_CURSOR || 0), supervisedJob=null, supervisorStarting=null, supervisedProgressAt=0, supervisedLastMessage='Đang chuẩn bị';
    var supervisedBatchSize=Number($.global.MTA_SUPERVISED_BATCH_SIZE || 4);
    var supervisedMaxBatches=Number($.global.MTA_SUPERVISED_MAX_BATCHES || 1);
    var supervisedPressure=$.global.MTA_SUPERVISED_PRESSURE || null;
    $.global.MTA_SUPERVISED_JOB=null;$.global.MTA_SUPERVISED_RESULT=null;$.global.MTA_SUPERVISED_CURSOR=null;$.global.MTA_SUPERVISED_SCOPE=null;$.global.MTA_SUPERVISED_BATCH_SIZE=null;$.global.MTA_SUPERVISED_PRESSURE=null;
    $.global.MTA_SUPERVISED_MAX_BATCHES=null;
    var oldRuler = app.preferences.rulerUnits, oldType = app.preferences.typeUnits;
    var oldDialogs = app.displayDialogs;
    var initial = app.documents.length ? app.activeDocument : null;
    var busy = false, cancelled = false, state = null, inputFolder = null, activeWorkerScope=null;
    var docs = [], docNames = [], i, pendingPages = [], pendingLog = null;
    var outputFolder = new Folder(root.fsName + '/output');
    for (i = 0; i < app.documents.length; i++) { docs.push(app.documents[i]); docNames.push(app.documents[i].name); }
    try {
        if(supervisedPath){
            supervisedJob=MJSON.parse(MTA.read(new File(supervisedPath)));
            if(supervisedJob.schema!==1 || !supervisedResult)throw Error('Cấu hình giám sát không hợp lệ.');
            if((new File(supervisedJob.cancel)).exists){cancelled=true;throw Error('Đã hủy trước khi bắt đầu.');}
        }
        app.preferences.rulerUnits = Units.PIXELS;
        app.preferences.typeUnits = TypeUnits.POINTS;
        app.displayDialogs = DialogModes.NO;
        var win = new Window('dialog', 'Manga Typesetter — ' + MTA.uiVersion);
        win.orientation = 'column'; win.alignChildren = 'fill';
        var tabs=win.add('tabbedpanel');tabs.alignChildren='fill';tabs.preferredSize=[780,570];
        function addTab(title){var tab=tabs.add('tab',undefined,title);tab.orientation='column';tab.alignChildren='fill';return tab;}
        var easyTab=addTab('Tự động (khuyên dùng)');
        var sourceTab=addTab('1. Nguồn & nhận diện'),engineTab=addTab('2. Engine clean');
        var typesetTab=addTab('3. Typeset & xuất'),advancedTab=addTab('4. Thử nghiệm nâng cao');tabs.selection=easyTab;
        var info = sourceTab.add('group'); info.add('statictext', undefined, 'Trang hiện tại:');
        var page = info.add('dropdownlist', undefined, docNames.length ? docNames : ['Chưa mở tài liệu']);
        page.preferredSize.width = 360; page.selection = 0;
        for (i = 0; i < docs.length; i++) if (docs[i] === initial) page.selection = i;
        var sourceRow = sourceTab.add('group');
        var chooseFolder = sourceRow.add('button', undefined, 'Chọn thư mục ảnh/PSD');
        var openSources = sourceRow.add('button', undefined, 'Dùng trang đang mở');
        var sourceInfo = sourceRow.add('statictext', undefined, docs.length + ' tài liệu đang mở'); sourceInfo.characters = 32;
        typesetTab.add('statictext', undefined, 'Bản dịch: mỗi câu một dòng; cả chương dùng [PAGE 1], [PAGE 2]…; \\n để ngắt dòng trong câu.');
        var translation = typesetTab.add('edittext', undefined, '', {multiline: true, scrolling: true});
        translation.preferredSize = [720, 125];
        var imports = typesetTab.add('group');
        var sourceTools=sourceTab.add('group');
        var openText = imports.add('button', undefined, 'Mở TXT/DOCX/XLSX');
        var openTranslations = imports.add('button', undefined, 'Thư mục bản dịch');
        var importResult = sourceTools.add('button', undefined, 'Mở manifest / dữ liệu chờ duyệt');
        var check = sourceTools.add('button', undefined, 'Kiểm tra Python');
        var settings = sourceTab.add('group');
        var rtl = settings.add('checkbox', undefined, 'Đọc phải sang trái'); rtl.value = true;
        settings.add('statictext', undefined, 'OCR:');
        var lang = settings.add('dropdownlist', undefined, ['eng', 'jpn', 'jpn_vert', 'chi_sim', 'chi_tra', 'kor', 'vie']); lang.selection = null; lang.helpTip = "Bắt buộc chọn: Nhật dọc = jpn_vert, Nhật ngang = jpn, Anh = eng";
        var presetRow=typesetTab.add('group');presetRow.add('statictext',undefined,'Preset chữ:');
        var presets = presetRow.add('dropdownlist', undefined, ['Thoại thường', 'Lời dẫn nhỏ', 'Thoại lớn']); presets.selection = 0;
        var aiDetector = settings.add('checkbox', undefined, 'AI bong bóng + chữ truyện');
        aiDetector.value = new File(root.fsName+'/models/balloon.onnx').exists;
        if(aiDetector.value)lang.selection=lang.find('jpn_vert');
        aiDetector.helpTip = 'Chọn detector cho bước scan. Engine 1107 còn chạy CTD/text/head riêng; tắt ô này không tắt inference của engine.';
        advancedTab.add('statictext',undefined,'Công cụ thử model riêng; không cấu hình engine clean. Chỉ dùng với Baseline.');
        var previewModels = advancedTab.add('group'); previewModels.add('statictext', undefined, 'Thử mask:');
        var maskChoice = previewModels.add('dropdownlist', undefined, ['CTD nâng cấp', 'Comic Text Mask', 'Koharu Layout 1152', 'CTD + Koharu']); maskChoice.selection = 0;
        var useLama = previewModels.add('dropdownlist', undefined, ['LaMa cục bộ', 'AOT Koharu', 'Tô nền trắng']); useLama.selection = 0;
        function inpaintMethod() { return ['lama','aot','white'][useLama.selection.index]; }
        var testModel = advancedTab.add('button', undefined, 'Thử model riêng — không phải preview engine');
        testModel.helpTip = 'Xem ảnh gốc, mask và kết quả thử; không thay đổi ảnh hoặc cài đặt clean cả chương.';
        var modelBatch = advancedTab.add('checkbox', undefined, 'Dùng mask + bộ phục hồi ở trên để clean cả chương (kiểm tra kết quả)');
        modelBatch.helpTip = 'Dùng mask toàn trang giống xem thử; có thể xóa nhầm tranh hoặc chữ ngoài thoại. Kết quả được đánh dấu cần kiểm tra.';
        var safetyOptions = advancedTab.add('group');
        var protectFaces = safetyOptions.add('checkbox', undefined, 'Bảo vệ đầu/mặt trong công cụ thử model'); protectFaces.value = true;
        protectFaces.helpTip = 'Không xóa trong vùng AI nhận ra là đầu/mặt; AI vẫn có thể bỏ sót mặt.';
        var layoutOptions=sourceTab.add('group');
        var koharuOrder = layoutOptions.add('checkbox', undefined, 'Sắp thứ tự theo panel Koharu'); koharuOrder.value = false;
        var magiOrder = layoutOptions.add('checkbox', undefined, 'Magi'); magiOrder.value = false; magiOrder.helpTip='Thử dùng Magi thay panel Koharu; nặng hơn.';
        var detectionRow = sourceTab.add('group'); detectionRow.add('statictext', undefined, 'Quét chữ:');
        var detailChoice = detectionRow.add('dropdownlist', undefined, ['Tiêu chuẩn', 'Kỹ — thêm ảnh phóng lớn', 'Kỹ + Koharu — thêm chữ ngoài bóng', 'Kỹ + HighRes 1920 (Beta)']); detailChoice.selection = 1;
        detailChoice.helpTip = 'HighRes cần AI và scripts/setup_koharu_highres.py. Dùng project mới. Bật panel Koharu để dùng thứ tự 1920. Bật dàn nhiều thùy để dùng vùng tách.';
        var hwRow = sourceTab.add('group'); hwRow.add('statictext', undefined, 'Tăng tốc:');
        var hwChoice = hwRow.add('dropdownlist', undefined, ['Tự động (Auto)', 'CPU (Mát máy / Ổn định)', 'CoreML (Apple Silicon)', 'CUDA (NVIDIA GPU)']); hwChoice.selection = 0;
        hwChoice.helpTip = 'Chọn phần cứng chạy AI: Auto tự nhận diện; CPU chạy mát máy và tránh tràn RAM/leak bộ nhớ; CoreML cho Mac M-series; CUDA cho card NVIDIA.';
        hwRow.add('statictext', undefined, 'Preset:');
        var workflowPresetChoice = hwRow.add('dropdownlist', undefined, ['Tùy chỉnh', 'Nhanh', 'Cân bằng', 'Chất lượng tối đa']); workflowPresetChoice.selection = 0;
        workflowPresetChoice.helpTip = 'Áp nhanh cấu hình quét, phần cứng và engine clean (fast / balanced / quality).';
        var hwSettingsFile = new File(Folder.userData.fsName + '/MangaTypesetterLite/hardware_profile.json');
        if (hwSettingsFile.exists) {
            try {
                var savedHw = MJSON.parse(MTA.read(hwSettingsFile));
                if (savedHw && typeof savedHw.index === 'number' && savedHw.index >= 0 && savedHw.index < 4) hwChoice.selection = savedHw.index;
            } catch (_) {}
        }
        hwChoice.onChange = function () {
            try {
                MTA.mkdir(Folder.userData.fsName + '/MangaTypesetterLite');
                MTA.write(hwSettingsFile, MJSON.stringify({index: hwChoice.selection.index, value: ['auto', 'cpu', 'coreml', 'cuda'][hwChoice.selection.index]}));
            } catch (_) {}
            state = null;
        };
        var fontRow = typesetTab.add('group'); fontRow.add('statictext', undefined, 'Font thoại:');
        var fontNames = [], fontIds = [];
        for (i = 0; i < app.fonts.length; i++) { fontNames.push(app.fonts[i].name); fontIds.push(app.fonts[i].postScriptName); }
        var font = fontRow.add('dropdownlist', undefined, fontNames); font.preferredSize.width = 270;
        font.selection = 0;
        for (i = 0; i < fontIds.length; i++) if (fontIds[i] === 'ArialMT') font.selection = i;
        fontRow.add('statictext', undefined, 'Cỡ chuẩn:');
        var minSize = fontRow.add('edittext', undefined, '10'); minSize.characters = 4;
        minSize.helpTip='Quy ước trang 1008×1440; tự tăng theo ảnh lớn. Ảnh 3024×4320 dùng cỡ pixel gấp 3.';
        fontRow.add('statictext', undefined, 'đến');
        var maxSize = fontRow.add('edittext', undefined, '32'); maxSize.characters = 4;
        maxSize.helpTip=minSize.helpTip;
        fontRow.add('statictext', undefined, 'Giãn dòng:');
        var leadingAuto = fontRow.add('checkbox', undefined, 'Tự động (Auto)'); leadingAuto.value = true;
        leadingAuto.helpTip = 'Tính giãn dòng theo chiều cao dấu tiếng Việt của font; Auto leading đi theo cỡ chữ khi bạn chỉnh về sau. Bỏ tick để nhập số.';
        var leading = fontRow.add('edittext', undefined, '1.30'); leading.characters = 4;
        leading.helpTip = 'Chỉ dùng khi bỏ tick Tự động. Tool giữ khoảng hở tối thiểu giữa các dòng để dấu tiếng Việt không chạm nhau.';
        typesetTab.add('statictext',undefined,'Thoại mặc định: khung chữ ngang, chỉnh bằng Horizontal Type Tool (T).');
        var roleFontRow = typesetTab.add('group');
        roleFontRow.add('statictext', undefined, 'Font ô vuông:');
        var boxFont = roleFontRow.add('dropdownlist', undefined, fontNames); boxFont.preferredSize.width = 200; boxFont.selection = font.selection.index;
        roleFontRow.add('statictext', undefined, 'Font chữ hét:');
        var shoutFont = roleFontRow.add('dropdownlist', undefined, fontNames); shoutFont.preferredSize.width = 200; shoutFont.selection = font.selection.index;
        for (i = 0; i < fontIds.length; i++) {
            if (fontIds[i] === 'Arial-ItalicMT') boxFont.selection = i;
            if (fontIds[i] === 'Arial-BoldMT') shoutFont.selection = i;
        }
        var saveFonts = roleFontRow.add('button', undefined, 'Lưu font & cỡ');
        var sampleFonts = roleFontRow.add('button', undefined, 'Font comic mẫu');
        var autoRoles = typesetTab.add('checkbox', undefined, 'Tự chọn font theo hình bong bóng (có thể sửa từng vùng)'); autoRoles.value = true;
        var autoSize = typesetTab.add('checkbox', undefined, 'Cỡ chữ lớn tự động theo bubble (tối đa 1,3× cỡ trung vị của trang)');
        autoSize.value = true;
        var multiLobe = typesetTab.add('checkbox', undefined, 'Dàn theo thùy xếp dọc (thử nghiệm)');
        multiLobe.value = false;
        multiLobe.helpTip = 'Dùng 2 hoặc 3 đoạn đã ngắt dòng để xếp vào các thùy có lòng rõ. Giữ một layer chữ có thể sửa. HighRes cũng thử chia vùng cho hai ID theo eo ngang hoặc dọc.';
        var sizingRow=typesetTab.add('group');sizingRow.add('statictext',undefined,'Cỡ toàn truyện:');
        var sizePolicy=sizingRow.add('dropdownlist',undefined,['Tự do theo bong bóng','Đồng đều, co khi bóng hẹp','Cố định tuyệt đối']);sizePolicy.selection=1;
        var standardSize=sizingRow.add('edittext',undefined,'18');standardSize.characters=5;
        sizingRow.add('statictext',undefined,'px chuẩn (trang 1008×1440)');
        standardSize.helpTip='Một cỡ chuẩn cho mọi trang; ảnh 3024×4320 tự nhân 3. Đồng đều ưu tiên ±10%, nhưng bóng hẹp được giảm thêm đến 65% để không tràn chữ. Cố định tuyệt đối không giảm cỡ; câu không vừa được đánh dấu cần rút gọn.';
        var uppercaseText = typesetTab.add('checkbox', undefined, 'In hoa chữ khi typeset (không đổi bản dịch đã lưu)');
        var fontSettingsFile = new File(Folder.userData.fsName + '/MangaTypesetterLite/font_profiles.json');
        function chooseFontById(control, id) {
            for (var n = 0; n < fontIds.length; n++) if (fontIds[n] === id) { control.selection = n; return true; }
            return false;
        }
        if (fontSettingsFile.exists) {
            try {
                var savedFonts = MJSON.parse(MTA.read(fontSettingsFile));
                chooseFontById(font, savedFonts.dialogue); chooseFontById(boxFont, savedFonts.box); chooseFontById(shoutFont, savedFonts.shout);
                if (typeof savedFonts.automatic === 'boolean') autoRoles.value = savedFonts.automatic;
                if(savedFonts.sizePolicy){var modeIndex={adaptive:0,uniform:1,fixed:2}[savedFonts.sizePolicy];if(modeIndex!==undefined)sizePolicy.selection=modeIndex;}
                if(savedFonts.standardSize>=4 && savedFonts.standardSize<=250)standardSize.text=String(savedFonts.standardSize);
            } catch (_) {}
        }
        var styleLibraryFile=new File(Folder.userData.fsName+'/MangaTypesetterLite/series_styles.json');
        var styleLibrary={schema:1,profiles:[]},styleLoadError='',supervisedStyleProfile=null;
        try{if(styleLibraryFile.exists)styleLibrary=MTAStyles.library(MJSON.parse(MTA.read(styleLibraryFile)));}catch(styleError){styleLoadError=String(styleError.message||styleError);}
        var styleRow=typesetTab.add('group');styleRow.add('statictext',undefined,'Style bộ truyện:');
        var seriesStyles=styleRow.add('dropdownlist',undefined,[]);seriesStyles.preferredSize.width=245;
        var manageStyles=styleRow.add('button',undefined,'Tạo / sửa / nhập TypeR');
        var easyStyleRow=easyTab.add('group');easyStyleRow.add('statictext',undefined,'Style bộ truyện:');
        var easySeriesStyles=easyStyleRow.add('dropdownlist',undefined,[]);easySeriesStyles.preferredSize.width=245;
        var easyManageStyles=easyStyleRow.add('button',undefined,'Tạo / sửa / nhập TypeR');
        function selectedStyleProfile(){return supervisedStyleProfile||(seriesStyles.selection&&seriesStyles.selection.index>0?styleLibrary.profiles[seriesStyles.selection.index-1]:null);}
        function refillSeriesStyles(id){
            var lists=[seriesStyles,easySeriesStyles];
            for(var c=0;c<lists.length;c++){lists[c].removeAll();lists[c].add('item','Theo font & cỡ hiện tại');lists[c].selection=0;
                for(var i=0;i<styleLibrary.profiles.length;i++){lists[c].add('item',styleLibrary.profiles[i].name);if(styleLibrary.profiles[i].id===id)lists[c].selection=i+1;}}
        }
        function selectSeriesByName(name){var id=null;for(var i=0;i<styleLibrary.profiles.length;i++)if(styleLibrary.profiles[i].name.toLowerCase()===String(name).toLowerCase())id=styleLibrary.profiles[i].id;refillSeriesStyles(id);}
        seriesStyles.onChange=function(){if(seriesStyles.selection && (!easySeriesStyles.selection||easySeriesStyles.selection.index!==seriesStyles.selection.index))easySeriesStyles.selection=seriesStyles.selection.index;};
        easySeriesStyles.onChange=function(){if(easySeriesStyles.selection && (!seriesStyles.selection||seriesStyles.selection.index!==easySeriesStyles.selection.index))seriesStyles.selection=easySeriesStyles.selection.index;};
        function editSeriesStyles(){
            if(styleLoadError){alert('Không đọc được thư viện style; chưa ghi đè file cũ. '+styleLoadError+'\n'+styleLibraryFile.fsName);return;}
            try{
                var current=selectedStyleProfile(),suggested=(typeof easyName!=='undefined'&&easyName.text)||(inputFolder?decodeURI(inputFolder.name):'Bộ truyện mới');
                var initial=current||MTAStyles.defaults(suggested,'series_'+MTA.unique(),options());
                var result=MTAStyleUI.edit(initial,{fontNames:fontNames,fontIds:fontIds,unique:MTA.unique,save:function(profile){
                    var next=MTAStyles.copy(styleLibrary),found=false;
                    for(var i=0;i<next.profiles.length;i++)if(next.profiles[i].id===profile.id){next.profiles[i]=profile;found=true;}
                    if(!found)next.profiles.push(profile);next=MTAStyles.library(next);
                    MTA.mkdir(styleLibraryFile.parent.fsName);MTA.writeCheckpoint(styleLibraryFile,MJSON.stringify(next));styleLibrary=next;
                }});
                if(result){refillSeriesStyles(result.id);status.text='Đã lưu style: '+result.name;}
            }catch(e){alert(String(e.message||e));}
        }
        manageStyles.onClick=easyManageStyles.onClick=editSeriesStyles;
        refillSeriesStyles(null);
        var dialogueFile=new File(Folder.userData.fsName+'/MangaTypesetterLite/dialogue_profiles.json'),dialogueLibrary={schema:1,profiles:[]},dialogueLoadError='';
        try{if(dialogueFile.exists)dialogueLibrary=MTADialogue.library(MJSON.parse(MTA.read(dialogueFile)));}catch(dialogueError){dialogueLoadError=String(dialogueError.message||dialogueError);}
        var dialoguePolicyButton=easyStyleRow.add('button',undefined,'Văn phong / xưng hô');
        var easyProjectSettings=easyStyleRow.add('button',undefined,'Dịch AI / project…');
        easyProjectSettings.onClick=function(){translationSetup.onClick();};
        var reviewPolicyRow=easyTab.add('group');
        var dialogueChoice=reviewPolicyRow.add('dropdownlist',undefined,[]);dialogueChoice.preferredSize.width=240;
        function refillDialogueChoice(selected){dialogueChoice.removeAll();dialogueChoice.add('item','Quy tắc dịch: theo tên bộ');dialogueChoice.selection=0;
            for(var dc=0;dc<dialogueLibrary.profiles.length;dc++){var entry=dialogueChoice.add('item',dialogueLibrary.profiles[dc].name);if(entry.text===selected)dialogueChoice.selection=dc+1;}}
        refillDialogueChoice(null);
        var addressReviewButton=reviewPolicyRow.add('button',undefined,'Rà xưng hô vol đã dịch (API)');
        var bilingualButton=reviewPolicyRow.add('button',undefined,'Nhật–Việt đã lưu');
        bilingualButton.onClick=function(){run(function(){var project=File.openDialog('Chọn project_*.json để mở bản đối chiếu Nhật–Việt','*.json');if(!project)return;
            var result=rpc({operation:'translation_bilingual_overview',project:project.fsName});if(!(new File(result.path)).execute())throw Error('Không mở được trình duyệt. Bản đối chiếu: '+result.path);});};
        addressReviewButton.onClick=function(){run(function(){MTAAddressReview.open({rpc:rpc,rulesLibrary:dialogueLibrary.profiles,setDialog:function(dialog){activeTaskDialog=dialog;}});});};
        function dialogueSeriesName(){if(dialogueChoice.selection&&dialogueChoice.selection.index>0)return dialogueLibrary.profiles[dialogueChoice.selection.index-1].name;var selected=selectedStyleProfile();return selected?selected.name:easyName.text;}
        dialoguePolicyButton.onClick=function(){
            if(dialogueLoadError){alert('Không đọc được thư viện văn phong; chưa ghi đè file cũ. '+dialogueLoadError);return;}
            try{
                var name=dialogueSeriesName(),saved=MTADialogue.find(dialogueLibrary,name);
                MTADialogue.edit(saved||{name:name,dialogue_review:true},function(value){
                    var next={schema:1,profiles:[]},found=false;
                    for(var i=0;i<dialogueLibrary.profiles.length;i++){var p=dialogueLibrary.profiles[i];if(p.name.toLowerCase()===value.name.toLowerCase()){next.profiles.push(value);found=true;}else next.profiles.push(p);}
                    if(!found)next.profiles.push(value);next=MTADialogue.library(next);
                    MTA.mkdir(dialogueFile.parent.fsName);MTA.writeCheckpoint(dialogueFile,MJSON.stringify(next));dialogueLibrary=next;
                    refillDialogueChoice(value.name);
                    status.text='Đã lưu văn phong và xưng hô: '+value.name+'. Dùng cho vol/project mới.';
                });
            }catch(e){alert(String(e.message||e));}
        };
        var exportRow = typesetTab.add('group');
        var setOutput = exportRow.add('button', undefined, 'Thư mục lưu');
        var outInfo = exportRow.add('statictext', undefined, outputFolder.fsName); outInfo.characters = 42;
        var png = exportRow.add('checkbox', undefined, 'PNG'), jpg = exportRow.add('checkbox', undefined, 'JPG');
        var formatRow = typesetTab.add('group'); formatRow.add('statictext', undefined, 'Lưu file chỉnh sửa:');
        var savePsd = formatRow.add('checkbox', undefined, 'PSD'); savePsd.value = true;
        var savePdf = formatRow.add('checkbox', undefined, 'PDF (gọn, flatten)');
        savePdf.helpTip = 'PDF nén JPEG, không giữ layer — dung lượng gần lưu tay. Cần chỉnh sửa lại thì dùng PSD.';
        var pdfLayers = formatRow.add('checkbox', undefined, 'PDF giữ layer (rất nặng)');
        pdfLayers.helpTip = 'Nhúng toàn bộ PSD vào PDF nên file có thể lớn gấp nhiều lần. Chỉ bật khi thật sự cần.';
        var repairExisting=typesetTab.add('button',undefined,'Sửa PDF/PSD hàng loạt: khung / font / giãn dòng / 5 tên / dấu câu');
        repairExisting.helpTip='Gộp mọi thao tác trong một lần xuất. Có tùy chọn ghi đè trực tiếp file gốc.';
        var colorRow = typesetTab.add('group'); colorRow.add('statictext', undefined, 'Màu xuất PSD/PDF/JPG:');
        var colorChoices = ['Giữ nguyên như ảnh gốc (khuyên dùng)', 'RGB', 'CMYK (theo Color Settings, nặng hơn khoảng 33%)'];
        var colorMode = colorRow.add('dropdownlist', undefined, colorChoices); colorMode.selection = 0; colorMode.preferredSize.width = 340;
        colorMode.helpTip = 'Không tự đổi sang CMYK. Giữ nguyên dùng đúng chế độ của ảnh gốc (ảnh xám vẫn là ảnh xám nên nhẹ nhất). Chỉ chọn CMYK khi nhà in yêu cầu và đã đặt profile trong Photoshop Color Settings. PNG xem trước vẫn xuất RGB.';
        function colorModeIndex() { return colorMode.selection ? colorMode.selection.index : 0; }
        var alreadyClean = engineTab.add('checkbox', undefined, 'Trang đã clean thủ công — chỉ tạo chữ, không thêm lớp clean tự động');
        var engineRow=engineTab.add('group');engineRow.add('statictext',undefined,'Engine clean:');
        var engineChoice=engineRow.add('dropdownlist',undefined,['Baseline']);engineChoice.selection=0;
        var engines=[{id:'baseline',version:'baseline-1',label:'Baseline',ready:true}],uiFeatures={},workflowPresets={},workflowPresetKeys=['','fast','balanced','quality'];
        var defaultVolumeBatchSize=4;
        var reviewAll = engineTab.add('checkbox', undefined, 'Duyệt từng trang trước khi áp dụng (clean hoặc typeset)'); reviewAll.value = false;
        var batchCleanOnly=engineTab.add('checkbox',undefined,'Chỉ clean cả chương — không cần bản dịch, không typeset');
        var skipMismatch=engineTab.add('checkbox',undefined,'Chương: bỏ trang lệch số câu, lưu dữ liệu để duyệt sau'); skipMismatch.value=true;
        var previewEngine=engineTab.add('button',undefined,'Xem thử clean theo engine đang chọn');
        var engineGuide=engineTab.add('statictext',undefined,
            'Baseline: xóa chữ trên nền phẳng. Art Draft: phục hồi nền phức tạp, cần duyệt bản nháp. 1107: dùng mask AI để kiểm tra chữ và nét vẽ.',
            {multiline:true});engineGuide.preferredSize=[720,32];
        var engineNote=engineTab.add('statictext',undefined,'',{multiline:true});engineNote.preferredSize=[720,60];
        var advancedNote=advancedTab.add('statictext',undefined,'',{multiline:true});advancedNote.preferredSize=[720,55];
        var redrawGuide=advancedTab.add('statictext',undefined,
            'Redraw chữ bìa: tách chữ trắng hoặc màu nổi. Redraw tiêu đề: dùng vùng chọn để xóa tên chương, chừa dòng MENU.',
            {multiline:true});redrawGuide.preferredSize=[720,32];
        var coverRedraw=advancedTab.add('group').add('button',undefined,'Redraw chữ bìa…');
        coverRedraw.helpTip='Trước khi mở script, dùng Rectangular Marquee khoanh sát chữ trắng hoặc chữ màu nổi trên trang đã chọn.';
        var titleRedraw=advancedTab.add('group').add('button',undefined,'Redraw tiêu đề từ vùng chọn…');
        titleRedraw.helpTip='Dùng Lasso hoặc Marquee khoanh tên chương, chừa số MENU. Có chế độ cho nền sáng, Content-Aware Fill và Remove Tool.';
        var hardRedraw=advancedTab.add('group').add('button',undefined,'Redraw vùng khó (AI/Tone)…');
        hardRedraw.helpTip='Dùng Rectangular Marquee khoanh vùng nền screentone, gradient hoặc nét vẽ phức tạp để xóa chữ mà vẫn bảo vệ nét tranh.';
        var assistToolsRow=advancedTab.add('group');
        var sfxAssist=assistToolsRow.add('button',undefined,'Quét & dịch SFX…');
        sfxAssist.helpTip='Quét tự động tiếng động (SFX) ngoài bong bóng, tra từ điển Nhật→Việt và chèn layer SFX có thể sửa.';
        var headerMenuAssist=assistToolsRow.add('button',undefined,'Xử lý MENU / Tiêu đề…');
        headerMenuAssist.helpTip='Tự nhận diện tiêu đề đầu chương / bảng MENU, giữ nguyên khung số MENU.xxx và thay tiêu đề tiếng Việt.';
        var actions = win.add('group');
        var scan = actions.add('button', undefined, 'Nhận diện và xem trước');
        var clean = actions.add('button', undefined, 'Clean');
        var typeset = actions.add('button', undefined, 'Typeset trang hiện tại');
        var chapter = actions.add('button', undefined, 'Cả chương: dùng bản dịch đã nhập');
        chapter.helpTip='Nút này dùng bản dịch có sẵn, chia trang bằng [PAGE 1], [PAGE 2]…; không gọi AI dịch. Để OCR, dịch và chèn tự động, dùng nút Bắt đầu ở tab Tự động.';
        var pendingButton = win.add('button', undefined, 'Trang chờ duyệt (0)'); pendingButton.enabled = false;
        var progress = win.add('progressbar', undefined, 0, 100); progress.preferredSize.height = 14;
        var status = win.add('statictext', undefined, 'Sẵn sàng. Bản gốc được giữ nguyên; kết quả nằm trong bản sao.'); status.characters = 90;
        var bottom = win.add('group'); bottom.alignment = 'right';
        var cancelButton = bottom.add('button', undefined, 'Hủy tác vụ');
        var close = bottom.add('button', undefined, 'Đóng');
        var controls = [dialoguePolicyButton, easyProjectSettings, addressReviewButton, bilingualButton, dialogueChoice, seriesStyles, easySeriesStyles, manageStyles, easyManageStyles, chooseFolder, openSources, page, openText, openTranslations, aiDetector, maskChoice, useLama, detailChoice, hwChoice, workflowPresetChoice, previewEngine, coverRedraw, titleRedraw, hardRedraw, sfxAssist, headerMenuAssist, testModel, modelBatch, protectFaces, koharuOrder, magiOrder, importResult, check, rtl, lang, presets, font, boxFont, shoutFont, autoRoles, saveFonts, sampleFonts, uppercaseText, autoSize, multiLobe, sizePolicy, standardSize, leadingAuto,
                        minSize, maxSize, leading, translation, setOutput, png, jpg, savePsd, savePdf, pdfLayers, repairExisting, colorMode, alreadyClean, engineChoice, reviewAll, batchCleanOnly, skipMismatch, scan, clean, typeset, chapter, pendingButton];
        repairExisting.onClick=function(){var selection=MTABatchEditor.choose({fontNames:fontNames,fontIds:fontIds});if(!selection)return;
            var folder,files=null;
            if(selection.pickFiles){
                files=File.openDialog('Chọn một hoặc nhiều PDF/PSD trong cùng thư mục',undefined,true);
                if(!files || !files.length)return;
                folder=files[0].parent;
            }else{
                folder=Folder.selectDialog('Chọn thư mục PDF/PSD có checkpoint của tool');if(!folder)return;
            }
            run(function(){var result=MTARepair.runFolder(folder,tick,selection,{files:files,pageRanges:selection.pageRanges}),saved=0,failed=0,names=0,dots=0,recovered=0;
                for(var i=0;i<result.pages.length;i++){var p=result.pages[i];if(p.output&&MTA.validOutput(p.output))saved++;if(p.status!=='complete')failed++;names+=p.replacements||0;dots+=p.dots||0;recovered+=(p.recovered||[]).length;}
                alert((result.log.cancelled?'Đã dừng. ':'')+'Đã lưu '+saved+'/'+result.total+' file đã chọn; tự sửa '+recovered+' vùng lỗi; đổi '+names+' lượt tên; chuẩn hóa '+dots+' chuỗi dấu chấm.\nCòn '+failed+' file cần xem log; vùng chưa sửa được vẫn giữ nguyên.\nKết quả: '+result.folder.fsName+'\nLog: batch_edit_log.json');});};
        var activeTaskDialog=null, volumeProgress='', lastUiUpdateAt=0;
        function tick(message, fraction) {
            if(supervisedJob && (new File(supervisedJob.cancel)).exists)cancelled=true;
            if(message)supervisedLastMessage=(volumeProgress?volumeProgress+' — ':'')+message;
            var now=(new Date()).getTime();
            if(supervisedJob && supervisedJob.progress && now-supervisedProgressAt>5000){
                try{MTA.write(new File(supervisedJob.progress),MJSON.stringify({message:supervisedLastMessage,at:now}));supervisedProgressAt=now;}catch(_){}
            }
            if (message) status.text = (volumeProgress ? volumeProgress+' — ' : '')+message;
            if (fraction !== undefined) progress.value = fraction;
            if (fraction !== undefined || now - lastUiUpdateAt >= 250) {
                lastUiUpdateAt = now;
                if(!supervisedPath)try{win.update();}catch(_){}
                if(activeTaskDialog)try{activeTaskDialog.update();}catch(_){}
            }
            return !cancelled;
        }
        function run(fn) {
            if (busy) return;
            busy = true; cancelled = false;
            for (var k = 0; k < controls.length; k++) controls[k].enabled = false;
            close.enabled = false;
            try { fn(); }
            catch (e) { status.text = e.message; alert('Manga Typesetter AI\n' + e.message + (e.line ? '\nDòng: ' + e.line : '')); }
            finally {
                busy = false; syncInputs(); close.enabled = true; win.update();
            }
        }
        function rpc(payload) {
            payload.ui_version=MTA.uiVersion;
            // A scan/clean worker can also outlive a crashed Photoshop process.
            // Recovered attempts share a worker lock for the entire supervised job.
            if(supervisedScope || activeWorkerScope)payload.worker_scope=supervisedScope || activeWorkerScope;
            if (typeof hwChoice !== 'undefined' && hwChoice && hwChoice.selection) {
                payload.accel = ['auto', 'cpu', 'coreml', 'cuda'][hwChoice.selection.index];
            }
            return MTA.request(root, payload, function (message) { return message ? tick(message) : tick(); });
        }
        function currentEngineId(){var e=engineChoice.selection?engines[engineChoice.selection.index]:null;return e?e.id:'baseline';}
        function featureReady(name){return !!(uiFeatures[name] && uiFeatures[name].ready);}
        function modelExperimentReady(){
            var name=['ctd','mask','koharu','hybrid'][maskChoice.selection.index];
            return featureReady('mask_'+name) && featureReady('inpaint_'+inpaintMethod()) && (!protectFaces.value || featureReady('head_guard'));
        }
        function syncInputs(){
            for(var ci=0;ci<controls.length;ci++)controls[ci].enabled=!busy;
            if(busy)return;
            var p=MTA.inputPolicy(currentEngineId(),{alreadyClean:alreadyClean.value,cleanOnly:batchCleanOnly.value,modelBatch:modelBatch.value,reviewAll:reviewAll.value,aiDetector:aiDetector.value});
            var e=engineChoice.selection?engines[engineChoice.selection.index]:null;
            coverRedraw.enabled=titleRedraw.enabled=hardRedraw.enabled=sfxAssist.enabled=headerMenuAssist.enabled=docs.length>0;
            previewEngine.enabled=p.preview && !!(e && e.ready) && docs.length>0;
            clean.enabled=p.clean && docs.length>0;typeset.enabled=p.typeset && !modelBatch.value && docs.length>0;
            scan.enabled=docs.length>0;alreadyClean.enabled=!batchCleanOnly.value && !modelBatch.value;
            batchCleanOnly.enabled=!alreadyClean.value;reviewAll.enabled=p.review;skipMismatch.enabled=p.skipMismatch;
            detailChoice.enabled=p.detail;aiDetector.enabled=featureReady('scan_ai');
            koharuOrder.enabled=featureReady('koharu') || (aiDetector.value && detailChoice.selection.index===3 && featureReady('koharu_highres'));
            if(!koharuOrder.enabled)koharuOrder.value=false;
            magiOrder.enabled=featureReady('magi');
            maskChoice.enabled=p.legacyTools;useLama.enabled=p.legacyTools;
            protectFaces.enabled=p.legacyTools && featureReady('head_guard');
            testModel.enabled=p.legacyTools && modelExperimentReady() && docs.length>0;
            modelBatch.enabled=p.fullPage && modelExperimentReady();
            var textControls=[translation,openText,openTranslations,presets,font,boxFont,shoutFont,minSize,maxSize,leading,autoRoles,saveFonts,sampleFonts,uppercaseText,autoSize,multiLobe,leadingAuto,sizePolicy,standardSize];
            for(var ti=0;ti<textControls.length;ti++)textControls[ti].enabled=p.typeset;
            var flexible=!sizePolicy.selection || sizePolicy.selection.index===0;
            minSize.enabled=maxSize.enabled=autoSize.enabled=p.typeset && flexible;standardSize.enabled=p.typeset && !flexible;
            pendingButton.enabled=pendingPages.length>0;
            if(typeof easyReport!=='undefined' && easyReport)easyReport.enabled=!!lastReportHtml;
            if(typeof easyPickPages!=='undefined' && easyPickPages)easyPickPages.enabled=!!easyFolder;
            engineNote.text=alreadyClean.value?'Chỉ typeset ảnh đã clean; không gọi engine clean.':(modelBatch.value?'Đang dùng công cụ mask toàn trang riêng, không dùng clean từng region.':'Preview và clean dùng engine '+currentEngineId()+'. '+(currentEngineId()==='baseline'?'Baseline giữ các safety gate hiện tại.':(currentEngineId()==='art_draft'?'AI tái tạo nền, kết quả cần kiểm tra; ảnh gốc được giữ.':'Engine kiểm tra mask/artwork; checkbox thử model bên tab 4 không thay đổi engine.')));
            advancedNote.text=currentEngineId()!=='baseline'?'Đã khóa công cụ legacy khi dùng '+currentEngineId()+'. Dùng preview ở tab Engine clean.':(modelExperimentReady()?'Công cụ riêng sẵn sàng. Kết quả cần kiểm tra; backend vẫn xác minh weights khi chạy.':'Thiếu model hoặc dependency cho tổ hợp đang chọn. Không tự tải thêm weights.');
        }
        sizePolicy.onChange=function(){syncInputs();};
        function selectedEngine() {
            if(!engineChoice.selection)throw Error('Hãy chọn engine clean.');
            var e=engines[engineChoice.selection.index];
            if(!e || !e.ready)throw Error('Engine thiếu model: '+(e && e.missing_models ? e.missing_models.join(', ') : 'không xác định'));
            return {id:e.id,version:e.version};
        }
        function selectSavedEngine(chosen){
            for(var ei=0;ei<engines.length;ei++)if(engines[ei].id===chosen.id && engines[ei].version===chosen.version){
                if(!engines[ei].ready)throw Error('Engine đã lưu thiếu model; kiểm tra Python/model trước khi mở manifest.');
                engineChoice.selection=ei;return;
            }
            throw Error('Không có đúng engine/version đã lưu: '+chosen.id+' '+chosen.version);
        }
        function loadEngines() {
            try {
                var data=rpc({operation:'list_engines'});if(!data.engines || !data.engines.length)throw Error('Danh sách engine rỗng');
                engines=data.engines;uiFeatures=data.ui_features || {};defaultVolumeBatchSize=data.default_batch_size===2?2:4;if(!featureReady('scan_ai'))aiDetector.value=false;
                if(typeof workflowPresetChoice!=='undefined' && workflowPresetChoice){
                    workflowPresets=data.workflow_presets || {};
                    workflowPresetChoice.removeAll();workflowPresetChoice.add('item','Tùy chỉnh');workflowPresetKeys=[''];
                    var presetOrder=['fast','balanced','quality'];
                    for(var pi=0;pi<presetOrder.length;pi++){var pk=presetOrder[pi];if(workflowPresets[pk]){workflowPresetKeys.push(pk);workflowPresetChoice.add('item',workflowPresets[pk].label || pk);}}
                    workflowPresetChoice.selection=0;
                }
                if(typeof detailChoice!=='undefined' && detailChoice && aiDetector.value && featureReady('koharu_highres') && detailChoice.selection && detailChoice.selection.index===1){
                    detailChoice.selection=3;
                }
                // MAGI is optional, but when installed its panel reading order
                // is more reliable on multi-column manga than spatial sorting.
                magiOrder.value=featureReady('magi');engineChoice.removeAll();var defaultIndex=0;
                for(var n=0;n<engines.length;n++){var item=engines[n];engineChoice.add('item',item.label+' — '+item.version+(item.ready?'':' [thiếu model]'));if(item.id===data.default)defaultIndex=n;}
                engineChoice.selection=defaultIndex;
            } catch(e) { status.text='Không tải được danh sách engine; dùng baseline offline khi có manifest.'; }
        }
        engineChoice.onChange=function(){state=null;if(currentEngineId()!=='baseline')modelBatch.value=false;syncInputs();};
        alreadyClean.onClick=function(){syncInputs();};
        batchCleanOnly.onClick=function(){syncInputs();};
        reviewAll.onClick=function(){syncInputs();};
        modelBatch.onClick=function(){if(modelBatch.value)reviewAll.value=false;syncInputs();};
        maskChoice.onChange=useLama.onChange=protectFaces.onClick=function(){syncInputs();};
        function selectedDoc() {
            if (!docs.length || !page.selection) throw Error('Hãy mở trang truyện trong Photoshop trước. Thư mục ảnh dùng nút Làm cả chương.');
            return docs[page.selection.index];
        }
        function options(doc) {
            var result = {font: fontIds[font.selection.index], fonts: {dialogue:fontIds[font.selection.index], box:fontIds[boxFont.selection.index], shout:fontIds[shoutFont.selection.index]}, automatic: autoRoles.value, uppercase: uppercaseText.value, autoSize: autoSize.value, min: Number(minSize.text), max: Number(maxSize.text), autoLeading: leadingAuto.value === true, leading: leadingAuto.value === true ? 1.30 : Number(leading.text)};
            result.autoLayout=true;
            if(multiLobe.value===true)result.multiLobe=true;
            result.sizePolicy=['adaptive','uniform','fixed'][sizePolicy.selection?sizePolicy.selection.index:1];
            if (!(result.leading >= 1 && result.leading <= 2.5) || (result.sizePolicy==='adaptive' && !(result.min >= 4 && result.max >= result.min && result.max <= 250)))
                throw Error('Cỡ chuẩn cần 4–250, min ≤ max; giãn dòng cần 1–2.5.');
            result.standardSize=Number(standardSize.text);
            var scale=doc?Math.max(1,Math.min(doc.width.as('px')/1008,doc.height.as('px')/1440)):1;
            result=MTA.letteringSizeOptions(result,scale);
            result.styleScale=scale;result.styleProfile=selectedStyleProfile()?MTAStyles.copy(selectedStyleProfile()):null;
            if(result.styleProfile){var missing=MTAStyles.missingFonts(result.styleProfile,fontIds);if(missing.length)throw Error('Font của bộ style chưa cài: '+missing.join(', '));}
            return result;
        }
        function translations() {
            // Local parsing also works when using offline preprocessed manifests.
            var lines = translation.text.replace(/\r\n/g, '\n').replace(/\r/g, '\n').split('\n');
            var pages = {}, n = '1', marked = false;
            for (var j = 0; j < lines.length; j++) {
                var value = lines[j].replace(/^\s+|\s+$/g, ''); if (!value) continue;
                var marker = /^(?:\[(?:PAGE|Trang)\s+(\d+)\]|(\d+))$/i.exec(value);
                if (marker) {
                    n = String(Number(marker[1] || marker[2]));
                    if (Number(n) < 1 || (pages[n] && pages[n].length)) throw Error('Marker trang không hợp lệ hoặc lặp: ' + n);
                    marked = true; if (!pages[n]) pages[n] = [];
                } else { if (!pages[n]) pages[n] = []; pages[n].push(value.replace(/\\n/g, '\n')); }
            }
            return {pages: pages, marked: marked, filename_pages: /\[Trang\s+\d+\]/i.test(translation.text)};
        }
        function detect(doc, reuseOcrEvidence) {
            var chosen=selectedEngine();
            if (!lang.selection) throw Error("Chọn OCR đúng chữ gốc: Nhật dọc = jpn_vert; Nhật ngang = jpn; Anh = eng.");
            var folder = MTA.mkdir(root.fsName + '/work/pages/' + MTA.unique());
            tick('Xuất ảnh tổng hợp: ' + doc.name, 10);
            var input = MTA.snapshot(doc, folder);
            tick((aiDetector.value ? 'AI bo bong bóng + OCR: ' : 'OpenCV + OCR: ') + doc.name, 25);
            var result = rpc({operation: 'scan', input: input.fsName, out: folder.fsName,
                              lang: lang.selection.text, psm: lang.selection.text === 'jpn_vert' ? 5 : 11, rtl: rtl.value, detector: aiDetector.value ? 'ai' : 'opencv',layout:magiOrder.value?'magi':(koharuOrder.value?'koharu':'opencv'), detail:['standard','multiscale','koharu','koharu_highres'][aiDetector.value ? detailChoice.selection.index : 0], skip_tesseract:reuseOcrEvidence===true});
            try { if (input.exists && input.remove && (new File(folder.fsName + '/original.png')).exists) input.remove(); } catch (_) {}
            var stored=new File(result.manifest),savedData=MJSON.parse(MTA.read(stored));
            savedData.engine_selection=chosen;savedData.ui_version=MTA.uiVersion;MTA.write(stored,MJSON.stringify(savedData));result.engine_selection=chosen;
            return {doc: doc, folder: folder, manifestPath: result.manifest, data: result, mapping: null, engine:chosen,
                    translationText: null, offline: false};
        }
        function ensureState() { var doc = selectedDoc(),chosen=selectedEngine(); if (!state || state.doc !== doc || !state.engine || state.engine.id!==chosen.id || state.engine.version!==chosen.version) state = detect(doc); return state; }
        function review(s, lines, onlyClean) {
            var regions = MJSON.parse(MJSON.stringify(s.data.regions));
            var mapping = [], j;
            if (s.mapping && s.translationText === translation.text) mapping = MJSON.parse(MJSON.stringify(s.mapping));
            else if (s.data.mapping && s.data.mapping.length && !translation.text.replace(/\s/g, '')) mapping = MJSON.parse(MJSON.stringify(s.data.mapping));
            else for (j = 0; j < regions.length; j++) mapping.push({id: regions[j].id, translation: lines[j] || '', clean: true});
            // Include every region, even if the saved mapping omitted some.
            var all = [];
            for (j = 0; j < regions.length; j++) {
                var found = null;
                for (var m = 0; m < mapping.length; m++) if (mapping[m].id === regions[j].id) found = mapping[m];
                all.push(found || {id: regions[j].id, translation: '', clean: true});
            }
            mapping = all;
            var reviewEngine=s.engine || selectedEngine();
            // A force flag saved by the baseline must never leak into another engine.
            if(reviewEngine.id!=='baseline')for(j=0;j<mapping.length;j++)mapping[j].force=false;
            var dlg = new Window('dialog', 'Kiểm tra vùng thoại và sửa mapping — ' + s.doc.name);
            dlg.orientation = 'column'; dlg.alignChildren = 'fill'; dlg.spacing = 5;
            dlg.add('statictext', undefined, 'Bấm khung trên ảnh hoặc chọn ID trong danh sách. Nhận diện chưa thay đổi ảnh gốc.');
            if (s.experimentalClean) dlg.add('statictext', undefined, 'Clean AI sẽ áp dụng mask TOÀN TRANG, không phụ thuộc lựa chọn clean từng vùng.');
            var mismatch = lines.length !== regions.length;
            dlg.add('statictext', undefined, regions.length + ' vùng / ' + lines.length + ' câu. ' +
                    (mismatch ? 'SỐ LƯỢNG KHÔNG KHỚP — kiểm tra từng ID trước khi áp dụng.' : 'Kiểm tra thứ tự trước khi áp dụng.'));
            var reviewActions = dlg.add('group');
            var accept = reviewActions.add('checkbox', undefined, 'Tôi đã kiểm tra mapping và câu dư.');
            reviewActions.add('button', undefined, 'Hủy', {name: 'cancel'});
            var ok = reviewActions.add('button', undefined, 'Áp dụng', {name: 'ok'});
            var body = dlg.add('group'); body.alignChildren = 'top';
            var picture=null, basePreview=null, reviewPreviewFile=null;
            var previewNames=['review_small.png','preview_small.png','original_small.png'];
            for(j=0;j<previewNames.length && !basePreview;j++){
                var previewFile=new File(s.folder.fsName+'/'+previewNames[j]);
                try{if(previewFile.exists)basePreview=ScriptUI.newImage(previewFile);}catch(_){}
            }
            if(basePreview){
                picture=body.add('image',undefined,basePreview);
                picture.preferredSize=[basePreview.size[0],basePreview.size[1]];
                picture.maximumSize=[440,520];
            }
            var editor = body.add('group'); editor.orientation = 'column'; editor.alignChildren = 'fill'; editor.spacing = 2;
            var list = editor.add('listbox', undefined, [], {multiselect: false}); list.preferredSize = [390, 65];
            var note = editor.add('statictext', undefined, '', {multiline: true}); note.preferredSize = [390, 60];
            var aiSuggest=editor.add('button',undefined,'Baberu + E5: gợi ý ghép câu trang này'); aiSuggest.enabled=!onlyClean && !s.offline && lines.length>0 && featureReady('alignment');
            var aiRow=editor.add('group'); var aiChoices=aiRow.add('dropdownlist',undefined,[]); aiChoices.preferredSize.width=240;
            var applyAi=aiRow.add('button',undefined,'Dùng câu gợi ý');applyAi.enabled=false;
            var aiResults=null;
            var trialClean = editor.add('button', undefined, 'Xem thử clean vùng đang chọn'); trialClean.enabled = !!picture && !alreadyClean.value && !s.offline && !s.experimentalClean;
            var reviewTools=editor.add('panel',undefined,'Nâng cao — thử guard riêng, không phải preview engine');reviewTools.alignChildren='fill';
            var guardPreview = reviewTools.add('button', undefined, 'Thử mask bảo vệ riêng (Baseline)'); guardPreview.enabled = false;
            var undoGuardPreview = reviewTools.add('button', undefined, 'Gỡ layer thử vừa thêm'); undoGuardPreview.enabled = false;
            var lastGuardLayer = null;
            var edit = editor.add('edittext', undefined, '', {multiline: true, scrolling: true}); edit.preferredSize = [390, 48];
            var coords = editor.add('group'), fields = [];
            coords.add('statictext', undefined, 'Khung đặt chữ x/y/w/h (px):');
            for (j = 0; j < 4; j++) { var field = coords.add('edittext', undefined, '0'); field.characters = 5; fields.push(field); }
            var geometry = editor.add('group');
            var applyRect = geometry.add('button', undefined, 'Sửa khung đặt chữ');
            var addRegion = geometry.add('button', undefined, 'Thêm vùng thủ công');
            var regionUp = geometry.add('button', undefined, 'Vùng ↑'), regionDown = geometry.add('button', undefined, 'Vùng ↓');
            var refreshPreview = editor.add('button', undefined, 'Xem lại ảnh gốc');
            refreshPreview.enabled = false;
            var cleanBox = editor.add('checkbox', undefined, 'Clean vùng này (bật để thử cả vùng thiếu tin cậy)');
            var roleRow = editor.add('group'); roleRow.add('statictext', undefined, 'Kiểu chữ vùng:');
            var roleChoice = roleRow.add('dropdownlist', undefined, ['Tự chọn', 'Thoại thường', 'Ô vuông / lời dẫn', 'Chữ hét']);
            var roleIds = ['auto', 'dialogue', 'box', 'shout']; roleChoice.selection = 0;
            var qwenFont = roleRow.add('button',undefined,'Qwen gợi ý'); qwenFont.enabled=!onlyClean && !s.offline && featureReady('font_qwen');
            var roleHint = editor.add('statictext', undefined, '');
            editor.add('statictext', undefined, 'Để trống để bỏ qua. Dùng ↑/↓ để đổi thứ tự câu giữa hai vùng.');
            var moves = editor.add('group');
            var up = moves.add('button', undefined, 'Đổi với vùng ↑'), down = moves.add('button', undefined, 'Đổi với vùng ↓');
            var mergeNext=editor.add('button',undefined,'Gộp câu kế vào vùng này, dồn lại các câu sau');
            mergeNext.helpTip='Dùng khi một cụm bóng nhận hai câu dịch. Tự dồn mapping và lấy câu dư vào vùng cuối, không bỏ câu.';
            var missingNote=editor.add('statictext',undefined,'');
            var pendingRow=editor.add('group');
            var pendingChoice=pendingRow.add('dropdownlist',undefined,[]);pendingChoice.preferredSize.width=255;
            var appendPending=pendingRow.add('button',undefined,'Ghép vào vùng');
            var omitPending=editor.add('checkbox',undefined,'Cho phép bỏ câu chưa ghép (file sẽ thiếu câu)');
            var typeReviewControls=[edit,coords,applyRect,addRegion,roleChoice,up,down,mergeNext,pendingChoice,omitPending];
            if(onlyClean)for(var tr=0;tr<typeReviewControls.length;tr++)typeReviewControls[tr].enabled=false;
            var selected = -1;
            function coverage() {
                var missing=MTA.unmappedTranslations(lines,mapping);pendingChoice.removeAll();
                for(var n=0;n<missing.length;n++){var item=pendingChoice.add('item',(missing[n]+1)+': '+lines[missing[n]].substr(0,35));item.lineIndex=missing[n];}
                if(missing.length)pendingChoice.selection=0;
                appendPending.enabled=!onlyClean && missing.length>0 && selected>=0;
                missingNote.text='Câu chưa ghép: '+missing.length+'/'+lines.length+'. Một vùng có thể nhận nhiều câu.';
                return missing;
            }
            function commit() { if (selected >= 0) { mapping[selected].translation = edit.text.replace(/\r/g, '\n'); mapping[selected].clean = cleanBox.value; mapping[selected].force = cleanBox.value && !regions[selected].auto_clean && reviewEngine.id === 'baseline'; mapping[selected].font_role = roleIds[roleChoice.selection ? roleChoice.selection.index : 0]; } coverage(); }
            appendPending.onClick=function(){
                if(selected<0 || !pendingChoice.selection)return;
                var index=pendingChoice.selection.lineIndex;
                edit.text+=(edit.text.replace(/\s/g,'')?'\n':'')+lines[index];commit();
            };
            aiSuggest.onClick=function(){
                try{commit();note.text='Đang đọc OCR và đối chiếu…';dlg.update();
                    aiResults=rpc({operation:'alignment_suggest',manifest:s.manifestPath,translations:lines});load();
                }catch(e){alert(e.message);}
            };
            applyAi.onClick=function(){
                if(selected<0 || !aiChoices.selection)return;
                commit();var idx=aiChoices.selection.lineIndex,newText=lines[idx], prior=mapping[selected].translation;
                for(var k=0;k<mapping.length;k++)if(k!==selected && mapping[k].translation===newText){mapping[k].translation=prior;break;}
                mapping[selected].translation=newText;load();
            };
            edit.onChange=commit;
            roleChoice.onChange=function(){ if (selected >= 0) { commit(); showRoleHint(); } };
            qwenFont.onClick=function(){
                try{if(selected<0)return;commit();roleHint.text='Đang hỏi Qwen; có thể mất một lúc…';dlg.update();
                    var result=rpc({operation:'font_suggest',manifest:s.manifestPath,region_id:regions[selected].id,text:edit.text});
                    var index=-1;for(var qi=0;qi<roleIds.length;qi++)if(roleIds[qi]===result.role)index=qi;
                    if(index<1){roleHint.text='Qwen chưa đưa nhãn hợp lệ; giữ lựa chọn hiện tại.';return;}
                    roleChoice.selection=index;commit();showRoleHint();roleHint.text+=' — Qwen gợi ý, hãy kiểm tra';
                }catch(e){alert(e.message);}
            };
            function showRoleHint() {
                if (selected < 0) return;
                var resolved = MTA.resolveTextRole(regions[selected], edit.text, roleIds[roleChoice.selection.index], autoRoles.value);
                var labels = {dialogue:'Thoại thường',box:'Ô vuông / lời dẫn',shout:'Chữ hét'};
                roleHint.text = 'Sẽ dùng font: ' + labels[resolved] + (roleChoice.selection.index === 0 ? ' (ước đoán)' : ' (đã chọn)');
            }
            mergeNext.onClick=function(){
                try{commit();var texts=MTA.mergeNextTranslation(lines,mapping,selected);
                    for(var n=0;n<texts.length;n++)mapping[n].translation=texts[n];load();
                }catch(e){alert(e.message);}
            };
            function load() {
                if (!list.selection) return;
                selected = list.selection.index; var region = regions[selected];
                for (var c = 0; c < 4; c++) fields[c].text = region.safe[c];
                edit.text = mapping[selected].translation;
                var choiceIndex = 0;
                for (var ri = 0; ri < roleIds.length; ri++) if (roleIds[ri] === mapping[selected].font_role) choiceIndex = ri;
                roleChoice.selection = choiceIndex; showRoleHint();
                var hasMask = new File(s.folder.fsName+'/masks/'+region.id+'.png').exists;
                guardPreview.enabled=reviewEngine.id==='baseline' && hasMask && !alreadyClean.value && !s.offline && !s.experimentalClean && featureReady('mask_ctd');
                cleanBox.value = MTA.cleanSelection(region,mapping[selected],reviewEngine.id);
                cleanBox.enabled = MTA.cleanControlEnabled(hasMask,s.offline,!!s.experimentalClean,reviewEngine.id);
                note.text = 'ĐANG CHỌN: ' + region.id + ' — CHƯA CLEAN\n' + (region.ocr_status==='punctuation_geometry' ? 'Dấu câu (hình học): ' : 'OCR: ') + region.source + '\n' + (reviewEngine.id!=='baseline' ? 'Cảnh báo scan/baseline: ' : '') + (region.warnings.join('; ') || 'Có thể xem thử clean.');
                aiChoices.removeAll();applyAi.enabled=false;
                if(aiResults){for(var ar=0;ar<aiResults.regions.length;ar++)if(aiResults.regions[ar].id===region.id){
                    var suggestion=aiResults.regions[ar];note.text='Baberu: '+suggestion.ocr+'\nĐiểm gợi ý chỉ để tham khảo; tự kiểm tra ngữ cảnh.';
                    for(var ac=0;ac<suggestion.candidates.length;ac++){var cand=suggestion.candidates[ac];var option=aiChoices.add('item',(cand.index+1)+' | '+lines[cand.index].substr(0,28)+' | '+cand.score);option.lineIndex=cand.index;}
                    if(aiChoices.items.length){aiChoices.selection=0;applyAi.enabled=true;}break;
                }}
                coverage();
            }
            function updatePicture(cleanPath) {
                if(!picture || s.offline)return;
                var prior=reviewPreviewFile;
                try {
                    var selector=selected>=0?regions[selected].id:null;
                    var previewData={schema:s.data.schema,width:s.data.width,height:s.data.height,
                                     analysis_size:s.data.analysis_size || [s.data.width,s.data.height],regions:regions};
                    var result=rpc({operation:'preview',data:previewData,folder:s.folder.fsName,selected:selector,
                                    clean_preview:cleanPath?String((new File(cleanPath)).name):null});
                    reviewPreviewFile=new File(result.preview);
                    picture.image=ScriptUI.newImage(reviewPreviewFile);
                    refreshPreview.enabled=!!cleanPath;
                    if(dlg.visible)dlg.update();
                } catch(e) {
                    if(cleanPath)picture.image=ScriptUI.newImage(new File(cleanPath));
                    else picture.image=basePreview;
                    if(dlg.visible)dlg.update();
                } finally {
                    if(prior){try{prior.remove();}catch(_){}}
                }
            }
            if(picture)picture.addEventListener('click',function(event){
                var image=picture.image.size, width=picture.size[0], height=picture.size[1];
                var hit=MTA.hitRegion(regions,s.data.width,s.data.height,image[0],image[1],
                                      width,height,event.clientX,event.clientY);
                if(hit<0 || hit===selected)return;
                commit();
                list.selection=hit;
                load();
                updatePicture();
            });
            list.onChange = function () { commit(); load(); updatePicture(); };
            trialClean.onClick=function(){
                try{
                    if(selected<0)return; commit(); var region=regions[selected];
                    if(reviewEngine.id==='baseline' && !region.auto_clean && !mapping[selected].force){note.text='Để thử clean '+region.id+', bật ô Clean vùng này bên dưới rồi bấm lại. Có thể cần sửa tay.';return;}
                    var chosen=reviewEngine;
                    var result=rpc({operation:'run_engine',engine_id:chosen.id,engine_version:chosen.version,manifest:s.manifestPath,mapping:[{id:region.id,translation:'Xem thử',clean:true,force:mapping[selected].force === true}],preview:true});
                    updatePicture(result.images?result.images.clean:result.preview);
                    if(result.experimental){note.text='XEM THỬ '+region.id+' — cần duyệt: '+((result.blocked||{})[region.id]||'kiểm tra mask');return;}
                    if(result.blocked && result.blocked[region.id]){note.text='KHÔNG CLEAN '+region.id+': '+result.blocked[region.id];return;}
                    note.text='ĐÃ XEM THỬ CLEAN: '+result.applied.join(', ')+'\nChỉ ảnh xem trước; chưa thêm layer vào Photoshop. Nhấn Clean ở cửa sổ chính để tạo bản sao.';
                }catch(e){alert(e.message);}
            };

            guardPreview.onClick=function(){
                try {
                    if(reviewEngine.id!=='baseline')throw Error('Công cụ guard riêng chỉ dành cho Baseline; dùng Xem thử clean vùng đang chọn.');
                    if(selected<0)return; commit(); var region=regions[selected];
                    var result=rpc({operation:'region_shadow_preview',manifest:s.manifestPath,region_id:region.id});
                    var modal=new Window('dialog','Mask thử — '+region.id); modal.orientation='column'; modal.alignChildren='fill';
                    modal.add('statictext',undefined,'Gốc | mask đỏ | clean thử. Kiểm tra chữ, viền và artwork trước khi thêm layer.');
                    var pic=modal.add('image',undefined,new File(result.comparison));pic.maximumSize=[1200,450];
                    modal.add('statictext',undefined,'Mask: '+result.guarded_pixels+' pixel; đã loại '+result.removed_pixels+' pixel; chưa xác minh artwork.');
                    var buttons=modal.add('group');buttons.add('button',undefined,'Đóng',{name:'cancel'});
                    var add=buttons.add('button',undefined,'Thêm layer thử',{name:'ok'});add.enabled=!!result.preview_applicable;
                    if(modal.show()===1){lastGuardLayer=MTA.addOverlay(s.doc,result.overlay,'CLEAN THỬ — '+region.id+' — CẦN KIỂM TRA');undoGuardPreview.enabled=true;note.text='Đã thêm layer thử '+region.id+'. Có thể gỡ bằng nút Gỡ layer thử.';}
                } catch(e){alert(e.message);}
            };
            undoGuardPreview.onClick=function(){try{if(lastGuardLayer){lastGuardLayer.remove();lastGuardLayer=null;}undoGuardPreview.enabled=false;note.text='Đã gỡ layer thử.';}catch(e){alert(e.message);}};

            function swap(offset) {
                commit(); var target = selected + offset;
                if (selected < 0 || target < 0 || target >= mapping.length) return;
                var old = mapping[selected].translation; mapping[selected].translation = mapping[target].translation; mapping[target].translation = old;
                load();
            }
            up.onClick = function () { swap(-1); }; down.onClick = function () { swap(1); };
            function rebuild(index) {
                selected = -1; // ignore selection-change events while rebuilding
                list.removeAll();
                for (var n = 0; n < regions.length; n++) list.add('item', (n+1) + '. ' + regions[n].id + ' | ' + MTA.cleanRegionStatus(regions[n],reviewEngine.id) + ' | ' + regions[n].source.substr(0,24));
                selected = -1; if (regions.length) list.selection = index; load(); updatePicture();
            }
            applyRect.onClick = function () {
                try { commit(); var rect = []; for (var c = 0; c < 4; c++) rect.push(Number(fields[c].text));
                    MTA.editSafe(regions[selected], rect); load(); updatePicture();
                } catch (e) { alert(e.message); }
            };
            addRegion.onClick = function () {
                try { commit(); var rect = []; for (var c = 0; c < 4; c++) rect.push(Number(fields[c].text));
                    var id = 'B' + (10000 + regions.length), manual = {id:id,box:rect.slice(0),safe:rect.slice(0),source:'Vùng thủ công',auto_clean:false,warnings:['Clean thủ công'],fill:[255,255,255]};
                    var probe = {schema:1,width:s.data.width,height:s.data.height,regions:[manual]}; MTA.validateManifest(probe,s.data.width,s.data.height);
                    regions.push(manual); mapping.push({id:id,translation:'',clean:false}); rebuild(regions.length-1);
                } catch (e) { alert(e.message); }
            };
            function moveRegion(offset) {
                commit(); var target = selected + offset; if (selected < 0 || target < 0 || target >= regions.length) return;
                var r = regions[selected], m = mapping[selected]; regions[selected]=regions[target]; mapping[selected]=mapping[target]; regions[target]=r; mapping[target]=m; rebuild(target);
            }
            regionUp.onClick=function(){moveRegion(-1);}; regionDown.onClick=function(){moveRegion(1);};
            refreshPreview.onClick=function(){updatePicture();};

            rebuild(0);
            ok.onClick = function () { commit(); if(!onlyClean && coverage().length && !omitPending.value){alert('Vẫn còn câu chưa ghép. Chọn câu trong danh sách và bấm Ghép vào vùng, hoặc thêm vùng thủ công.');return;} if (!accept.value) { alert('Hãy kiểm tra và đánh dấu xác nhận mapping.'); return; } dlg.close(1); };
            var accepted;
            try {accepted=dlg.show()===1;}
            finally {if(reviewPreviewFile){try{reviewPreviewFile.remove();}catch(_){}}}
            if(!accepted){cancelled=true;throw Error('Đã hủy kiểm tra mapping');}
            s.mapping = mapping; s.translationText = translation.text;
            s.reviewLines=lines.slice(0);s.allowOmitted=omitPending.value;
            // Offline mapping edits are persisted without requiring Python.
            s.data = MJSON.parse(MTA.read(new File(s.manifestPath)));
            s.data.regions = regions;
            s.data.ui_version=MTA.uiVersion;
            s.data.expected_translations=lines.slice(0);
            s.data.unmapped_translation_indexes=MTA.unmappedTranslations(lines,mapping);
            s.data.mapping = mapping; MTA.write(new File(s.manifestPath), MJSON.stringify(s.data));
            return mapping;
        }
        function prepareClean(s, onlyClean) {
            if(onlyClean && alreadyClean.value)throw Error('Trang đã clean thủ công: bỏ chọn chế độ này trước khi chạy Clean.');
            if (alreadyClean.value && s.experimentalClean) throw Error('Trang đang chờ dùng AI clean toàn trang; hãy bỏ chọn Trang đã clean thủ công.');
            if (alreadyClean.value) return {applied: [], skipped: [], overlay: null};
            if (onlyClean) {
                var anySelected=false;
                for(var si=0;si<s.mapping.length;si++)if(s.mapping[si].clean){anySelected=true;break;}
                if(!anySelected)throw Error('Chưa chọn vùng nào để clean. Bật Clean vùng này trong hộp duyệt rồi thử lại.');
            }
            if (s.experimentalClean) {
                if ((s.engine || selectedEngine()).id !== 'baseline') throw Error('Không thể dùng engine đã chọn cùng chế độ mask toàn trang; hãy bỏ chọn mask toàn trang.');
                if (s.offline) throw Error('Clean AI thử nghiệm cần ảnh và manifest trong dự án.');
                tick('AI clean thử nghiệm trên toàn trang…', 60);
                return rpc({operation:'model_batch_clean', manifest:s.manifestPath,
                            mapping:onlyClean ? cleanMapping(s.mapping) : s.mapping,
                            method:s.experimentalClean.method, lama:s.experimentalClean.lama, inpaint:s.experimentalClean.inpaint, protect_faces:s.experimentalClean.protect_faces !== false});
            }
            if (s.offline) {
                if ((s.engine || selectedEngine()).id !== 'baseline') throw Error('Manifest offline không hỗ trợ engine này; hãy scan lại để dùng engine đã lưu.');
                if (/(^|\+)(jpn|chi_|kor)/.test(s.data.lang || '') && (s.data.clean_ids || []).length && s.data.clean_policy_version !== 2)
                    throw Error('Overlay CJK cũ chưa qua bộ lọc an toàn mới. Chạy Python clean lại manifest trước khi nhập; không dùng lớp clean cũ.');
                var wanted = [], saved = s.data.clean_ids || [], skipped = [];
                for (var j = 0; j < s.mapping.length; j++) {
                    if (!s.mapping[j].translation.replace(/\s/g, '') || !s.mapping[j].clean) continue;
                    for (var k = 0; k < s.data.regions.length; k++) if (s.data.regions[k].id === s.mapping[j].id) {
                        if (s.data.regions[k].auto_clean || s.mapping[j].force === true) wanted.push(s.mapping[j].id); else skipped.push(s.mapping[j].id);
                    }
                }
                wanted.sort(); saved = saved.slice(0).sort();
                if (wanted.join(',') !== saved.join(','))
                    throw Error('Mapping clean khác kết quả tiền xử lý. Chạy CLI clean với manifest đã sửa, rồi nhập lại; hoặc chọn Trang đã clean thủ công.');
                var overlay = new File(s.folder.fsName + '/clean_overlay.png');
                if (wanted.length && !overlay.exists) throw Error('Thiếu clean_overlay.png. Chạy CLI clean trước.');
                return {applied: wanted, skipped: skipped, overlay: overlay.fsName};
            }
            tick('Tạo mặt nạ clean theo mapping đã duyệt…', 60);
            var engine=s.engine || selectedEngine();
            return rpc({operation:'run_engine',engine_id:engine.id,engine_version:engine.version,manifest:s.manifestPath,mapping:onlyClean ? cleanMapping(s.mapping) : s.mapping,
                        preview:!!onlyClean,preserve_manifest:s.chapterIntegrity===true});
        }
        function cleanMapping(mapping) {
            var copy=MJSON.parse(MJSON.stringify(mapping));
            for(var i=0;i<copy.length;i++) if(!copy[i].translation.replace(/\s/g,'')) copy[i].translation='Clean không typeset';
            return copy;
        }
        function chapterRender(engine) {
            var formats=[];
            if(savePdf.value)formats.push('pdf');
            if(savePsd.value)formats.push('psd');
            if(png.value)formats.push('png');
            if(jpg.value)formats.push('jpg');
            return {version:1,formats:formats,pdfLayers:pdfLayers.value,engine:engine,
                    typography:options(null),color:colorModeIndex(),alreadyClean:alreadyClean.value,
                    previewOnly:savePdf.value&&!pdfLayers.value&&!savePsd.value};
        }
        function chapterRequest(cfg, runId, file, render, operation) {
            return {operation:operation,project:cfg.project,run_id:runId,
                    page_id:decodeURI(file.name),input:file.fsName,render:render};
        }
        function prepareChapterExport(cfg, runId, file){
            var request=chapterRequest(cfg,runId,file,cfg.chapterRender,'translation_output_inspect');
            request.include_mapping=true;
            request.editable_only=cfg.chapterRender.pdfLayers===true || !savePdf.value;
            var receipt=rpc(request);
            if(receipt.state!=='ready')throw Error(receipt.reason||'Output đã tồn tại, cần đối soát');
            var issue=chapterMappingIssue(receipt.page);
            if(issue)throw Error(issue);
            if(receipt.mapping_revision!==receipt.page.integrity_revision || receipt.page.page_id!==request.page_id)
                throw Error('Sai trang hoặc mapping trước khi dàn chữ');
            request.operation='translation_output_publish';
            request.revision=receipt.revision;
            return {request:request,page:receipt.page};
        }
        function chapterMappingIssue(page) { return MTAChapterExport.mappingIssue(page); }
        function cleanupChapterStage(stage) { MTAChapterExport.cleanupStage(stage); }
        function build(s, onlyClean, save, keepOpen) {
            return MTAChapterExport.build(s, onlyClean, save, keepOpen, {
                exports:{psd:savePsd.value,pdf:savePdf.value,pdfLayers:pdfLayers.value,png:png.value,jpg:jpg.value},
                alreadyClean:alreadyClean.value, outputFolder:outputFolder, color:colorModeIndex(),
                typography:options, prepareClean:prepareClean, tick:tick, cancelled:function(){return cancelled;}
            });
        }
        // Shared volume pipeline: scan -> OCR -> translate -> clean -> typeset for a list of pages.
        // cfg: project, profile, title, note(text), label, [engine], [folder], [indices], [output].
        function canRefreshPageLayout(data,page,oldLayout,newLayout){
            if(oldLayout===newLayout)return false;
            var ids={},i,j,k;
            for(i=0;i<page.segments.length;i++){
                var s=page.segments[i];ids[s.id]=true;
                if(s.source_status==='verified'||s.source_status==='user_corrected'||s.ruby&&s.ruby.length||
                   s.source_status==='excluded'&&!(s.exclusion&&s.exclusion.auto))return false;
            }
            for(i=0;i<data.runs.length;i++){
                var run=data.runs[i],blocked=run.blocked_ids||[];
                for(j=0;j<blocked.length;j++)if(ids[blocked[j]])return false;
                for(j=0;j<run.groups.length;j++){
                    var refs=(run.groups[j].targets||[]).concat(run.groups[j].context||[]);
                    for(k=0;k<refs.length;k++)if(ids[refs[k].id]||refs[k].page_id===page.page_id)return false;
                }
            }
            return true;
        }

        function volumeSeconds(started){
            return Math.max(0, (new Date()).getTime()-started)/1000;
        }
        function addVolumeTiming(timings,stage,seconds){
            timings[stage]=(timings[stage]||0)+seconds;
        }
        function paymentRequired(error){
            return /\bAPI HTTP 402\b/.test(String(error && (error.message||error)));
        }
        function volumeAbortMessage(reason){
            var hint=paymentRequired(reason)?
                ' Hãy kiểm tra thanh toán hoặc số dư API.':
                (/API HTTP (401|403)|Chưa có API key/.test(String(reason))?
                    ' Hãy kiểm tra API key/quyền truy cập với nhà cung cấp; nhập key mới vào ô API key trong script rồi chạy lại cùng thư mục kết quả.':'');
            return 'Đã dừng dịch: '+reason+'. Các trang đã xuất vẫn được giữ; chạy lại để tiếp tục.'+hint;
        }
        function jpegInputs(sources, indices){
            var pages=[];
            for(var i=0;i<indices.length;i++){
                var index=indices[i],file=sources[index],name=decodeURI(file.name);
                if(file.fsName && /\.jpe?g$/i.test(name))pages.push({input:file.fsName,page_id:name,ordinal:index+1});
            }
            return pages;
        }
        function jpegScanSettings(){
            return {lang:lang.selection.text,psm:lang.selection.text==='jpn_vert'?5:11,rtl:rtl.value,
                detector:aiDetector.value?'ai':'opencv',layout:magiOrder.value?'magi':(koharuOrder.value?'koharu':'opencv'),
                detail:['standard','multiscale','koharu','koharu_highres'][aiDetector.value ? detailChoice.selection.index : 0],engine:selectedEngine(),ui_version:MTA.uiVersion};
        }
        function cleanupAheadScratch(folder){
            if(!folder || !folder.exists)return;
            try{
                var items=folder.getFiles();
                for(var i=0;i<items.length;i++){
                    if(items[i] instanceof Folder)cleanupAheadScratch(items[i]);
                    else try{items[i].remove();}catch(_){}
                }
                folder.remove();
            }catch(_){}
        }
        function buildScanAheadPlan(sources,nextIndices,cfg,loadProjectFn){
            var aheadJpegs=jpegInputs(sources,nextIndices);
            if(!aheadJpegs.length)return {plan:null,scratch:null};
            var useSnapshot=!!(cfg.snapshotScanAhead || (typeof MTA!=='undefined' && MTA.snapshotScanAheadEnabled));
            if(!useSnapshot)return {plan:{pages:aheadJpegs,settings:jpegScanSettings(),pressure:cfg.pressureFile||null},scratch:null};
            var known={},data=null,i;
            try{data=loadProjectFn();}catch(_){}
            if(data && data.pages)for(i=0;i<data.pages.length;i++)known['$'+data.pages[i].page_id]=true;
            var pending=[],paths=[];
            for(i=0;i<aheadJpegs.length;i++){
                if(!known['$'+aheadJpegs[i].page_id]){pending.push(aheadJpegs[i]);paths.push(aheadJpegs[i].input);}
            }
            if(!pending.length)return {plan:null,scratch:null};
            var inspected=null;
            try{inspected=rpc({operation:'inspect_input_memory',paths:paths,requested_channels:3}).items;}catch(_){inspected=null;}
            if(!inspected || inspected.length!==pending.length)
                return {plan:{pages:pending,settings:jpegScanSettings(),pressure:cfg.pressureFile||null},scratch:null};
            var maxItems=(typeof cfg.snapshotScanAheadMaxItems==='number' && cfg.snapshotScanAheadMaxItems>=1 && cfg.snapshotScanAheadMaxItems<=4)?Math.floor(cfg.snapshotScanAheadMaxItems):1;
            var byteBudget=(typeof cfg.snapshotScanAheadByteBudget==='number' && cfg.snapshotScanAheadByteBudget>0)?Math.floor(cfg.snapshotScanAheadByteBudget):(128*1024*1024);
            var planned=[],queuedBytes=0,scratch=null;
            for(i=0;i<pending.length && planned.length<maxItems;i++){
                if(cfg.pressureFile && (new File(cfg.pressureFile)).exists)break;
                var entry=pending[i],meta=inspected[i];
                if(!meta || meta.unknown || meta.heavy)continue;
                var estBytes=(Number(meta.width)||0)*(Number(meta.height)||0)*4;
                if(!estBytes || queuedBytes+estBytes>byteBudget)break;
                if(meta.direct_jpeg===true){
                    planned.push(entry);queuedBytes+=estBytes;continue;
                }
                var snapDoc=null;
                try{
                    if(!scratch)scratch=MTA.mkdir(root.fsName+'/work/pages/.snap_ahead_'+MTA.unique());
                    var sub=MTA.mkdir(scratch.fsName+'/'+entry.ordinal);
                    var openTok=(MTA.perf&&MTA.perf.enabled())?MTA.perf.begin('photoshop_open',{page_id:entry.page_id,stage_name:'scan_ahead_snapshot'}):null;
                    snapDoc=app.open(sources[entry.ordinal-1]);
                    if(openTok)MTA.perf.end(openTok,{ok:true});
                    var w=Math.round(snapDoc.width.as('px')),h=Math.round(snapDoc.height.as('px'));
                    var modeName=String(snapDoc.mode||'');
                    var profileName='';
                    try{profileName=String(snapDoc.colorProfileName||'');}catch(_){}
                    var snapFile=MTA.snapshot(snapDoc,sub);
                    planned.push({
                        input:entry.input,page_id:entry.page_id,ordinal:entry.ordinal,
                        input_kind:'snapshot',snapshot:snapFile.fsName,size:[w,h],
                        orientation:meta.orientation||1,color_mode:modeName,color_profile:profileName
                    });
                    queuedBytes+=estBytes;
                }catch(_){
                    // Skip failed snapshot cleanly; foreground sequential scan handles this page.
                }finally{
                    if(snapDoc){
                        var closeTok=(MTA.perf&&MTA.perf.enabled())?MTA.perf.begin('photoshop_close',{page_id:entry.page_id,stage_name:'scan_ahead_snapshot'}):null;
                        try{snapDoc.close(SaveOptions.DONOTSAVECHANGES);}catch(_){}
                        if(closeTok)MTA.perf.end(closeTok,{ok:true});
                    }
                }
            }
            if(!planned.length){cleanupAheadScratch(scratch);return {plan:null,scratch:null};}
            return {plan:{pages:planned,settings:jpegScanSettings(),pressure:cfg.pressureFile||null,max_items:maxItems,max_decoded_bytes:byteBudget},scratch:scratch};
        }
        function runVolume(cfg){
            var project=cfg.project;cfg.label=cfg.label||'';
            var oldWorkerScope=activeWorkerScope;activeWorkerScope=project;
            function loadProject(){return rpc({operation:'translation_load',project:project});}
            function latestRun(data){if(!data.runs.length)throw Error('Chưa có lượt dịch');return data.runs[data.runs.length-1];}
            function fileMb(path){try{var f=new File(path);return f.exists?Math.round(f.length/104857.6)/10:null;}catch(_){return null;}}
            var srcFolder=cfg.folder||inputFolder,savedOutput=outputFolder,rep2=null,logFile=null,log=cfg.sharedLog||[],failed=cfg.sharedFailures||[];
            // Seconds accumulated across retries by page, with separate attempt samples by group.
            var timings=cfg.sharedTimings||{pages:{},groups:{}},scanFailures=[],chosen,autoExcluded=0;
            function addFailure(item){for(var fi=0;fi<failed.length;fi++)if(failed[fi].group_id===item.group_id && failed[fi].stage===item.stage){failed[fi]=item;return;}failed.push(item);}
            function pageTiming(page){return timings.pages[page]||(timings.pages[page]={});}
            function measurePage(page,stage,work){
                var started=(new Date()).getTime();
                try{return work();}finally{addVolumeTiming(pageTiming(page),stage,volumeSeconds(started));}
            }
            function updateGroupTimings(run){
                if(!run)return;
                for(var i=0;i<run.groups.length;i++){
                    var group=run.groups[i],attempts=(group.prior_attempts||[]).concat(group.attempts||[]),samples=[];
                    for(var j=0;j<attempts.length;j++){
                        var a=attempts[j],sample={at:a.at,status:a.status};
                        if(typeof a.draft_seconds==='number')sample.draft=a.draft_seconds;
                        if(typeof a.review_seconds==='number')sample.review=a.review_seconds;
                        if(sample.draft!==undefined||sample.review!==undefined)samples.push(sample);
                    }
                    if(samples.length)timings.groups[group.id]=samples;
                }
            }
            function writeVolumeCheckpoint(current){
                var pending=[],runId=current?current.id:null;
                if(current)for(var i=0;i<current.groups.length;i++)if(current.groups[i].status!=='completed')pending.push(current.groups[i].id);
                var file=new File(outputFolder.fsName+'/draft_'+(runId||'scan_pending')+'.json');
                var body={run_id:runId,project:project,auto_excluded:autoExcluded,
                    blocked_source_ids:current?current.blocked_ids:[],remaining_groups:pending,
                    translation_failures:failed,pages:log,timings:timings};
                if(cfg.chapterManaged)rpc({operation:'translation_output_checkpoint',project:project,value:body});
                else MTA.writeCheckpoint(file,MJSON.stringify(body));
                return file;
            }
            function abortVolume(reason){
                addFailure({stage:'autopilot',error:reason});
                var data=loadProject(),current=data.runs.length?latestRun(data):null;
                updateGroupTimings(current);
                return {log:log,logFile:writeVolumeCheckpoint(current),failed:failed,scanFailures:scanFailures,
                    engine:chosen,autoExcluded:autoExcluded,aborted:true,abortReason:reason};
            }
            if(cfg.output)outputFolder=cfg.output;
            try{
                if(!lang.selection || !/^jpn/.test(lang.selection.text))throw Error('Hãy chọn OCR Nhật trước khi chạy volume.');
                if(!savePsd.value && !savePdf.value)throw Error('Hãy bật lưu PSD hoặc PDF ở phần xuất.');
                chosen=cfg.engine||selectedEngine();if(!cfg.streamLimit)rpc((function(q){var pk=(typeof workflowPresetChoice!=='undefined'&&workflowPresetChoice&&workflowPresetChoice.selection&&typeof workflowPresetKeys!=='undefined')?workflowPresetKeys[workflowPresetChoice.selection.index]:'';if(pk)q.preset=pk;return q;})({operation:'translation_profile',project:project,profile:cfg.profile}));
                var sources=srcFolder?MTA.volumeSourceFiles(srcFolder,cfg.pageNames):docs.slice(0);
                if(!sources.length)throw Error('Không có trang để xử lý.');
                var names={};for(var ck=0;ck<sources.length;ck++){var nm=decodeURI(sources[ck].name);if(names[nm])throw Error('Tên trang bị trùng: '+nm);names[nm]=true;}
                var order=[];if(cfg.indices){for(var oi=0;oi<cfg.indices.length;oi++)if(cfg.indices[oi]>=0&&cfg.indices[oi]<sources.length)order.push(cfg.indices[oi]);}else{for(var oj=0;oj<sources.length;oj++)order.push(oj);}
                var chunkPageIds=[];for(var cp=0;cp<order.length;cp++)chunkPageIds.push(decodeURI(sources[order[cp]].name));
                var scanOrder=cfg.scanIndices||order,scannedOrder=[],layoutWarnings={},scanYield=false,nativeReplies={};
                for(var ox=0;ox<scanOrder.length;ox++){
                    var ix=scanOrder[ox];volumeProgress=cfg.label+'Trang '+(ox+1)+'/'+scanOrder.length;if(!tick('Nhận diện và đọc chữ',5+10*ox/scanOrder.length))throw Error('Đã hủy');var doc=null,own=false;
                    var page=decodeURI(sources[ix].name);
                    if(srcFolder && !nativeReplies['$'+page] && jpegInputs(sources,[ix]).length){
                        var partSize=cfg.pressureFile && (new File(cfg.pressureFile)).exists?1:4;
                        var inputs=jpegInputs(sources,scanOrder.slice(ox,ox+partSize)),pendingJpegs=[];
                        for(var jp=0;jp<inputs.length;jp++)if(!nativeReplies['$'+inputs[jp].page_id])pendingJpegs.push(inputs[jp]);
                        var scanResult=rpc({operation:'scan_and_ocr_batch',project:project,pages:pendingJpegs,settings:jpegScanSettings()});
                        for(var nr=0;nr<scanResult.pages.length;nr++)nativeReplies['$'+scanResult.pages[nr].page_id]=scanResult.pages[nr];
                    }
                    try{measurePage(page,'scan',function(){
                        var nativePage=nativeReplies['$'+page];
                        if(nativePage && nativePage.status==='failed')throw Error(nativePage.error);
                        if(nativePage && nativePage.status==='ready'){
                            var pageTimes=pageTiming(page),nativeTimes=nativePage.timings||{};
                            if(pageTimes.scan===undefined && typeof nativeTimes.scan==='number')addVolumeTiming(pageTimes,'scan',nativeTimes.scan);
                            if(pageTimes.baberu===undefined && typeof nativeTimes.baberu==='number')addVolumeTiming(pageTimes,'baberu',nativeTimes.baberu);
                            var desiredLayout=magiOrder.value?'magi':(koharuOrder.value?'koharu':'opencv');
                            if(nativePage.layout!==desiredLayout)layoutWarnings[page]=nativePage.layout;
                            if(nativePage.checkpoint_detail && jpegScanSettings().detail==='koharu_highres' && nativePage.checkpoint_detail!=='koharu_highres')
                                layoutWarnings[page]='Giữ checkpoint '+nativePage.checkpoint_detail+' / '+nativePage.layout+' (chưa quét HighRes)';
                            return;
                        }
                        var openScanTok = (srcFolder && MTA.perf && MTA.perf.enabled()) ? MTA.perf.begin('photoshop_open', { page_id: page, stage_name: 'scan' }) : null;
                        doc=srcFolder?app.open(sources[ix]):sources[ix];own=!!srcFolder;
                        if (openScanTok) MTA.perf.end(openScanTok, { ok: true });
                        var existing=null,data=loadProject();
                        for(var pi=0;pi<data.pages.length;pi++)if(data.pages[pi].page_id===decodeURI(doc.name))existing=data.pages[pi];
                        if(existing){if(existing.ordinal!==ix+1)throw Error('Thứ tự trang đã đổi; hãy tạo project mới hoặc index lại.');var tmp=MTA.mkdir(root.fsName+'/work/pages/'+MTA.unique());var snap=MTA.snapshot(doc,tmp);rpc({operation:'translation_verify_page',manifest:existing.manifest,snapshot:snap.fsName});try{snap.remove();tmp.remove();}catch(_){}
                            var oldManifest=MJSON.parse(MTA.read(new File(existing.manifest))),wantedLayout=magiOrder.value?'magi':(koharuOrder.value?'koharu':'opencv');
                            var oldLayout=oldManifest.layout_model||'opencv';
                            if(canRefreshPageLayout(data,existing,oldLayout,wantedLayout)){
                                var rescanned=detect(doc,true);rpc({operation:'translation_index',project:project,manifest:rescanned.manifestPath,page_id:decodeURI(doc.name),ordinal:ix+1});
                            }else if(jpegScanSettings().detail==='koharu_highres' && !oldManifest.koharu_highres){
                                layoutWarnings[decodeURI(doc.name)]='Giữ checkpoint '+oldLayout+' (chưa quét HighRes)';
                            }else if(oldLayout!==wantedLayout)layoutWarnings[decodeURI(doc.name)]=oldLayout;
                        }
                        else{var scanned=detect(doc,true);rpc({operation:'translation_index',project:project,manifest:scanned.manifestPath,page_id:decodeURI(doc.name),ordinal:ix+1});}
                        });
                        if(!nativeReplies['$'+page] || nativeReplies['$'+page].status!=='ready'){
                            measurePage(page,'baberu',function(){rpc({operation:'translation_auto_ocr_page',project:project,page_id:decodeURI(doc.name)});});
                        }
                        scannedOrder.push(ix);
                    }catch(scanError){
                        if(cancelled||scanError.workerUnresponsive||paymentRequired(scanError))throw scanError;
                        var failedName=decodeURI(sources[ix].name);
                        for(var sl=log.length-1;sl>=0;sl--)if(log[sl].page===failedName)log.splice(sl,1);
                        log.push({page:failedName,status:'failed',stage:'scan',error:String(scanError.message||scanError)});
                        scanFailures.push(failedName);
                        if(cfg.ordered)return abortVolume('Chưa chuẩn bị được trang '+failedName+'; '+String(scanError.message||scanError));
                    }finally{if(own&&doc)doc.close(SaveOptions.DONOTSAVECHANGES);if(own && app.documents && app.documents.length===0){try{app.purge(PurgeTarget.ALLCACHES);}catch(_){} try{$.gc();}catch(_){}}}
                    // Finish at least one scanned page, then checkpoint it and
                    // restart before opening more pages under memory pressure.
                    if(cfg.pressureFile && scannedOrder.length && (new File(cfg.pressureFile)).exists){scanYield=true;break;}
                }
                var preparedThrough=cfg.streamLimit;
                if(scanYield && cfg.streamLimit)cfg.streamLimit=Math.min(cfg.streamLimit,scannedOrder[scannedOrder.length-1]+1);
                if(scannedOrder.length){
                    try{ rpc({operation:'translation_auto_exclude',project:project,max_page_ordinal:cfg.streamLimit}); }catch(_){}
                }
                if(cfg.profile.vision_mode && cfg.profile.vision_mode!=='off'){
                    for(var offset=0;offset<scannedOrder.length;offset+=4){
                        var visualPages=[];
                        for(var vp=offset;vp<Math.min(offset+4,scannedOrder.length);vp++)visualPages.push(decodeURI(sources[scannedOrder[vp]].name));
                        var request=visualPages.length===1?
                            {operation:'translation_visual_ocr_page',project:project,page_id:visualPages[0]}:
                            {operation:'translation_visual_ocr_batch',project:project,page_ids:visualPages};
                        var numeric,startedVisual;
                        try{
                            do{
                                startedVisual=(new Date()).getTime();
                                numeric=rpc(request).data;
                                var seconds=volumeSeconds(startedVisual),counts=numeric.attempted_by_page;
                                if(counts && numeric.attempted){
                                    for(var name in counts)addVolumeTiming(pageTiming(name),'visual_ocr',seconds*counts[name]/numeric.attempted);
                                }else addVolumeTiming(pageTiming(visualPages[0]),'visual_ocr',seconds);
                            }while(!numeric.done);
                        }catch(ve){
                            addVolumeTiming(pageTiming(visualPages[0]),'visual_ocr',volumeSeconds(startedVisual));
                            if(cancelled||ve.workerUnresponsive||paymentRequired(ve))throw ve;
                            addFailure({group_id:visualPages.join(', '),stage:'visual_ocr',error:String(ve.message||ve)});
                        }
                    }
                }
                var exportOrder=[];
                for(var ei=0;ei<order.length;ei++){
                    for(var si=0;si<scannedOrder.length;si++)if(order[ei]===scannedOrder[si]){exportOrder.push(order[ei]);break;}
                }
                order=exportOrder;
                if(!order.length){
                    var pendingState=loadProject(),pendingRun=pendingState.runs.length?latestRun(pendingState):null;
                    updateGroupTimings(pendingRun);
                    var pending=writeVolumeCheckpoint(pendingRun);
                    var failedPages=0;for(var fp=0;fp<log.length;fp++)if(log[fp].status==='failed')failedPages++;
                    var pendingReport=null;
                    if(pendingRun)try{pendingReport=rpc({operation:'translation_report',project:project,log:pending.fsName,title:cfg.title});}catch(pe){if(pe.workerUnresponsive)throw pe;}
                    return {log:log,logFile:pending,failed:failed,scanFailures:scanFailures,summary:pendingReport?pendingReport.summary:{pages:log.length,ok:0,look:0,fix:failedPages},html:pendingReport?pendingReport.html:null,engine:chosen};
                }
                volumeProgress='';
                // Autopilot: auto-exclude non-dialogue, retry transient errors with backoff,
                // park groups that keep failing; the bridge watches worker liveness between slices.
                // Cast extraction is not injected automatically: its first-page
                // lookahead can disclose future information to earlier groups.
                var run=null,report=null,aheadPrepared={plan:null,scratch:null};
                if(cfg.ordered && !scanYield && cfg.nextScanIndices && !(cfg.pressureFile && (new File(cfg.pressureFile)).exists)){
                    aheadPrepared=buildScanAheadPlan(sources,cfg.nextScanIndices,cfg,loadProject);
                }
                try{
                    do{
                        if(!tick(cfg.label+'Dịch tự động'+(report?': '+report.completed+'/'+report.total+' nhóm':'…'),30))throw Error('Đã hủy');
                        var autoRequest={operation:'translation_autopilot',project:project,budget_seconds:140};
                        if(cfg.streamLimit){autoRequest.max_page_ordinal=cfg.streamLimit;autoRequest.max_groups=1;autoRequest.max_slice_attempts=1;}
                        if(cfg.ordered){
                            autoRequest.ordered=true;
                            if(aheadPrepared.plan && !(cfg.pressureFile && (new File(cfg.pressureFile)).exists)){
                                autoRequest.scan_ahead=aheadPrepared.plan;
                            }
                        }
                        if(run)autoRequest.run_id=run.id; else {autoRequest.retry_parked=true; if(cfg.forceNewRun)autoRequest.force_new_run=true;}
                        report=rpc(autoRequest);run={id:report.run_id};
                        if(report.auto_excluded)autoExcluded=report.auto_excluded.count;
                    }while(!report.done && !report.aborted);
                }finally{
                    cleanupAheadScratch(aheadPrepared.scratch);
                }
                for(var pk=0;pk<report.parked.length;pk++)addFailure({group_id:report.parked[pk].group_id,error:report.parked[pk].error});
                if(report.aborted)return abortVolume(report.abort_reason);
                // Clear stale systemic failures after the provider has recovered.
                for(var oldFailure=failed.length-1;oldFailure>=0;oldFailure--)
                    if(failed[oldFailure].stage==='autopilot')failed.splice(oldFailure,1);
                // Tighten only the lines that would be lettered cramped (non-fatal if it cannot run).
                try{
                    var shortened=0,sr=null;
                    do{
                        if(!tick(cfg.label+'Rút gọn dòng quá dài'+(shortened?' ('+shortened+')':'…'),45))throw Error('Đã hủy');
                        sr=rpc({operation:'translation_auto_shorten',project:project,run_id:run.id,budget_seconds:140,page_ids:cfg.streamLimit?chunkPageIds:null,max_pages_per_call:cfg.streamLimit?1:null});shortened+=sr.shortened.length;
                        if(sr.timings)for(var shortPage in sr.timings)addVolumeTiming(pageTiming(shortPage),'shorten',sr.timings[shortPage]);
                        if(sr.abort_reason)return abortVolume(sr.abort_reason);
                    }while(!sr.done);
                }catch(se){if(se.workerUnresponsive||paymentRequired(se)||/hủy/.test(String(se.message)))throw se;addFailure({stage:'auto_shorten',error:String(se.message||se)});}
                var current=latestRun(loadProject());
                for(var qr=0;qr<current.groups.length;qr++){
                    var qg=current.groups[qr],needsQuote=false,needsSlip=false;if(qg.status!=='completed')continue;
                    if(cfg.streamLimit){var inChunk=false;for(var tq=0;tq<qg.targets.length;tq++)for(var tp=0;tp<chunkPageIds.length;tp++)if(qg.targets[tq].page_id===chunkPageIds[tp])inChunk=true;if(!inChunk)continue;}
                    // Do not rewrite any group whose output already exists: a
                    // resumed partial batch must not desynchronise earlier PDFs.
                    var exported=false;for(var et=0;et<qg.targets.length;et++)for(var el=0;el<log.length;el++)if(log[el].page===qg.targets[et].page_id && log[el].files && (log[el].files.pdf||log[el].files.psd))exported=true;
                    if(exported)continue;
                    for(var qv=0;qv<qg.results.length;qv++){var qt=qg.results[qv].semantic_translation.toLowerCase();if(/(?:anh|em|chị|cô|chú|bác|ông|bà)\s+yêu|yêu\s+(?:anh|em|chị|cô|chú|bác|ông|bà)/.test(qt))needsQuote=true;}
                    if(cfg.profile.vision_mode && cfg.profile.vision_mode!=='off')for(var st=0;st<qg.targets.length;st++){
                        if(!/[\u3040-\u30ff]{2,}(?:…|[.\uff0e]{2,})/.test(qg.targets[st].jp.replace(/「[^」]*」/g,'')))continue;
                        for(var sv=0;sv<qg.results.length;sv++)if(qg.results[sv].id===qg.targets[st].id){
                            var sf=qg.results[sv].flags||[];for(var sx=0;sx<sf.length;sx++)if(sf[sx]==='needs_review'||sf[sx]==='ocr_suspect')needsSlip=true;
                        }
                    }
                    if(needsQuote){if(!tick('Rà xưng hô nhóm '+(qr+1)+'/'+current.groups.length,55))throw Error('Đã hủy');
                        for(var retryQuote=0;retryQuote<2;retryQuote++){
                            try{var quoteResult=rpc({operation:'translation_repair_quote',project:project,run_id:run.id,group_id:qg.id}).data;
                                if(!quoteResult.attempted || quoteResult.changed.length)break;
                            }catch(qe){if(qe.workerUnresponsive||paymentRequired(qe))throw qe;addFailure({group_id:qg.id,stage:'quote_retry',error:String(qe.message||qe)});break;}
                        }
                    }
                    if(needsSlip){if(!tick('Rà câu nói nhịu nhóm '+(qr+1)+'/'+current.groups.length,55))throw Error('Đã hủy');
                        try{rpc({operation:'translation_repair_slip',project:project,run_id:run.id,group_id:qg.id});}
                        catch(sle){if(cancelled||sle.workerUnresponsive||paymentRequired(sle))throw sle;addFailure({group_id:qg.id,stage:'slip_retry',error:String(sle.message||sle)});}
                    }
                }
                current=latestRun(loadProject());updateGroupTimings(current);
                var managedExport=cfg.chapterManaged&&!cfg.chapterPreview;
                var maps=managedExport?[]:rpc({operation:'translation_draft_mapping',project:project,run_id:run.id,page_ids:cfg.streamLimit?chunkPageIds:null}).data.pages;
                for(var bx=0;bx<order.length;bx++){
                    var bi=order[bx],stage=null;if(!tick(cfg.label+'Xoá chữ gốc và chèn chữ trang '+(bx+1)+'/'+order.length,65+30*bx/order.length))throw Error('Đã hủy');var d=null,owned=false;
                    for(var oldLog=log.length-1;oldLog>=0;oldLog--)if(log[oldLog].page===decodeURI(sources[bi].name))log.splice(oldLog,1);
                    try{
                        var openExpTok = (srcFolder && MTA.perf && MTA.perf.enabled()) ? MTA.perf.begin('photoshop_open', { run_id: run ? run.id : null, page_id: decodeURI(sources[bi].name), stage_name: 'export' }) : null;
                        d=srcFolder?app.open(sources[bi]):sources[bi];owned=!!srcFolder;
                        if (openExpTok) MTA.perf.end(openExpTok, { ok: true });
                        if (MTA.perf && MTA.perf.enabled()) MTA.perf.setContext({ run_id: run ? run.id : null, page_id: decodeURI(d.name) });
                        var receipt=null,request=null,found=null;
                        if(managedExport){
                            var prepared=prepareChapterExport(cfg,run.id,sources[bi]);
                            request=prepared.request;found=prepared.page;
                        }else{
                            for(var mi=0;mi<maps.length;mi++)if(maps[mi].page_id===decodeURI(d.name))found=maps[mi];
                        }
                        if(found && found.page_id!==decodeURI(d.name))throw Error('Tài liệu Photoshop khác trang cần xuất');
                        if(!found)throw Error('Thiếu mapping trang');var mf=new File(found.manifest),saved=MJSON.parse(MTA.read(mf));MTA.validateManifest(saved,d.width.as('px'),d.height.as('px'));
                        if(!request&&found.source_jpeg)rpc({operation:'translation_verify_jpeg',project:project,page_id:found.page_id,input:sources[bi].fsName});
                        if(!request&&found.source_snapshot)rpc({operation:'translation_verify_snapshot',project:project,page_id:found.page_id,input:sources[bi].fsName});
                        if(request){
                            stage=MTA.mkdir(outputFolder.fsName+'/.mmt-export-'+MTA.unique());
                            if(!found.source_jpeg&&!found.source_snapshot){
                                var sourceSnapshot=MTA.snapshot(d,stage);
                                rpc({operation:'translation_verify_page',project:project,manifest:found.manifest,snapshot:sourceSnapshot.fsName});
                                sourceSnapshot.remove();
                            }
                        }
                        var s={doc:d,folder:mf.parent,manifestPath:mf.fsName,data:saved,mapping:found.mapping,reviewLines:[],
                            allowOmitted:!request,offline:false,engine:chosen,draft:true,chapterOutput:!!request,
                            chapterIntegrity:!!request,allowHiddenDraft:!!(request && (request.editable_only || (typeof savePsd!=='undefined' && savePsd.value))),
                            chapterStage:stage,draftReview:found.review,
                            readingOrderReview:layoutWarnings[found.page_id],timings:pageTiming(found.page_id)};
                        build(s,false,true,false);
                        if(request){
                            request.stage=stage.fsName;request.native_verified=s.nativeVerified;
                            if(s.hiddenReviewPublish)request.allow_hidden_layers=true;
                            receipt=rpc(request);s.savedFiles=receipt.files;
                        }
                        var priority=[];for(var pr=0;pr<found.review.length;pr++)if(found.review[pr].priority==='high')priority.push(found.review[pr]);
                        var reviewFile=null;
                        if(s.savedFiles && s.savedFiles.psd && s.savedFiles.pdf && !pdfLayers.value)
                            reviewFile=s.savedFiles.psd;
                        log.push({page:found.page_id,manifest:found.manifest,status:'draft',integrity:receipt?receipt.state:'preview',engine:chosen,required:found.required_count,mapped:found.mapping.length,priority_review:priority,review:found.review,reading_order_review:layoutWarnings[found.page_id]||null,clean_skipped:s.cleanResult.skipped,clean_applied:(s.cleanResult.applied||[]).length,clean_layers:s.cleanLayerCount||0,geometry_clipped:s.cleanResult.geometry_clipped||{},art_inpaint_review:s.cleanResult.art_inpaint_ids || [],manual_text:s.manualText,layout_fallback:s.layoutFallback,contrast_review:s.contrastReview,layout_review:s.layoutReview,files:s.savedFiles,review_file:reviewFile,pdf_mb:s.savedFiles&&s.savedFiles.pdf?fileMb(s.savedFiles.pdf):null,psd_mb:s.savedFiles&&s.savedFiles.psd?fileMb(s.savedFiles.psd):null});
                    }catch(be){if(be.workerUnresponsive)throw be;log.push({page:decodeURI(sources[bi].name),status:'failed',error:String(be.message||be)});}
                    finally{if(stage)cleanupChapterStage(stage);if(owned&&d){var closeExpTok=(MTA.perf&&MTA.perf.enabled())?MTA.perf.begin('photoshop_close',{stage_name:'export_source'}):null;d.close(SaveOptions.DONOTSAVECHANGES);if(closeExpTok)MTA.perf.end(closeExpTok,{ok:true});}if(MTA.perf&&MTA.perf.enabled())MTA.perf.flush();if(owned && app.documents && app.documents.length===0){try{app.purge(PurgeTarget.ALLCACHES);}catch(_){} try{$.gc();}catch(_){}}}
                    logFile=writeVolumeCheckpoint(current);
                    if(cfg.pressureFile && cfg.streamLimit && bi+1<sources.length && (new File(cfg.pressureFile)).exists){
                        return {log:log,logFile:logFile,failed:failed,scanFailures:scanFailures,engine:chosen,
                                autoExcluded:autoExcluded,aborted:report.aborted,abortReason:report.abort_reason,
                                memoryYield:true,nextStart:bi+1};
                    }
                }
                var reportNote='';
                try{
                    var rep2=rpc({operation:'translation_report',project:project,log:logFile.fsName,title:cfg.title});
                    reportNote=' Báo cáo: '+rep2.summary.ok+' trang ổn, '+rep2.summary.look+' nên xem, '+rep2.summary.fix+' cần sửa.';
                    if(cfg.openReport!==false){try{(new File(rep2.html)).execute();}catch(_){}}
                }catch(re){if(re.workerUnresponsive)throw re;reportNote=' (Không tạo được báo cáo: '+String(re.message||re)+')';}
                cfg.note('Đã xuất bản nháp; kiểm tra báo cáo '+logFile.fsName+'. Sự cố: '+failed.length+'; OCR/dịch chưa được tự xác nhận.'+reportNote);
                return {log:log,logFile:logFile,failed:failed,scanFailures:scanFailures,summary:rep2?rep2.summary:null,html:rep2?rep2.html:null,engine:chosen,autoExcluded:autoExcluded,aborted:report.aborted,abortReason:report.abort_reason,
                    preparedThrough:scanYield?cfg.streamLimit:preparedThrough};
            }catch(error){
                if(paymentRequired(error))return abortVolume(String(error.message||error));
                throw error;
            }finally{volumeProgress='';outputFolder=savedOutput;activeWorkerScope=oldWorkerScope;}
        }

        // Bounded, chronological batches; the project run grows without
        // retranslating previous groups, and each completed page is exported.
        function volumePageFinished(entry){
            return !!(entry && entry.status==='draft' && entry.integrity==='verified' && typeof entry.mapped==='number' &&
                typeof entry.required==='number' && isFinite(entry.mapped) && isFinite(entry.required) && entry.mapped>=0 && entry.required>=0 &&
                entry.mapped===Math.floor(entry.mapped) && entry.required===Math.floor(entry.required) &&
                entry.mapped===entry.required && entry.files &&
                (!savePdf.value || MTA.validOutput(entry.files.pdf)) &&
                (!savePsd.value || MTA.validOutput(entry.files.psd)));
        }
        function volumePending(files,log){
            var entries={},pending=[],i,entry,name,reason;
            for(i=0;i<log.length;i++)entries[log[i].page]=log[i];
            for(i=0;i<files.length;i++){
                name=decodeURI(files[i].name);entry=entries[name];
                if(volumePageFinished(entry))continue;
                reason=!entry?'not_processed':(entry.status==='integrity_pending'?'integrity_pending':entry.status==='failed'?'failed':
                       entry.integrity==='preview'?'preview_only':
                       (entry.status==='draft' && (typeof entry.mapped!=='number' || typeof entry.required!=='number' ||
                        !isFinite(entry.mapped) || !isFinite(entry.required) || entry.mapped<0 || entry.required<0 || entry.mapped!==Math.floor(entry.mapped) ||
                        entry.required!==Math.floor(entry.required) || entry.mapped!==entry.required)?'mapping_incomplete':'output_invalid'));
                pending.push({page:name,reason:reason,error:entry && entry.error?entry.error:null});
            }
            return pending;
        }
        function memoryBatchEnd(files,start,size,heavyPages){
            var end=Math.min(files.length,start+size),i,j,name;
            for(i=start;i<end;i++){
                name=decodeURI(files[i].name);
                for(j=0;j<(heavyPages||[]).length;j++)if(heavyPages[j]===name)return i===start?i+1:i;
            }
            return end;
        }
        function runStreamingVolume(cfg){
            var files=MTA.volumeSourceFiles(cfg.folder,cfg.pageNames);
            if(!files.length)throw Error('Không có trang để xử lý.');
            cfg.chapterRender=chapterRender(cfg.engine);
            cfg.chapterPreview=cfg.chapterRender.previewOnly===true;
            var pageIds=[],recoverable={};
            for(var index=0;index<files.length;index++)pageIds.push(decodeURI(files[index].name));
            var pending=rpc({operation:'translation_output_preflight',project:cfg.project,
                page_ids:pageIds,render:cfg.chapterRender}).recoverable||[];
            for(var pendingIndex=0;pendingIndex<pending.length;pendingIndex++)recoverable['$'+pending[pendingIndex]]=true;
            var state,previous,forceNewRun=false;
            function presetQuery(q){
                var pk=(typeof workflowPresetChoice!=='undefined'&&workflowPresetChoice&&workflowPresetChoice.selection&&typeof workflowPresetKeys!=='undefined')?workflowPresetKeys[workflowPresetChoice.selection.index]:'';
                if(pk)q.preset=pk;
                return q;
            }
            if(cfg.resumeSavedProfile){
                state=rpc({operation:'translation_load',project:cfg.project});
                previous=state.runs.length?state.runs[state.runs.length-1]:null;
                if(!previous || !previous.streaming){
                    rpc(presetQuery({operation:'translation_profile',project:cfg.project,profile:cfg.profile}));
                    state=rpc({operation:'translation_load',project:cfg.project});
                    previous=state.runs.length?state.runs[state.runs.length-1]:null;
                }
            }else{
                state=rpc({operation:'translation_load',project:cfg.project});
                previous=state.runs.length?state.runs[state.runs.length-1]:null;
                if(previous && previous.streaming){
                    var compat=rpc(presetQuery({operation:'translation_stream_profile_compat',project:cfg.project,profile:cfg.profile}));
                    if(compat && compat.has_streaming_run && compat.compatible===false){
                        var changedText=(compat.changed_fields&&compat.changed_fields.length)?compat.changed_fields.join(', '):'cấu hình dịch';
                        var startFresh=typeof confirm==='function'&&confirm(
                            'Thư mục này đang có lượt dịch cũ ('+(compat.completed_groups||0)+'/'+(compat.total_groups||0)+' nhóm) với cấu hình khác ('+changedText+').\n\n'+
                            '• Bấm OK (Có) để TẠO LƯỢT DỊCH MỚI với cấu hình mới (giữ nguyên toàn bộ OCR đã quét).\n'+
                            '• Bấm Cancel (Không) để GIỮ CẤU HÌNH CŨ và chạy tiếp các trang chưa xong.'
                        );
                        if(startFresh){
                            rpc(presetQuery({operation:'translation_profile',project:cfg.project,profile:cfg.profile}));
                            state=rpc({operation:'translation_load',project:cfg.project});
                            previous=null;
                            forceNewRun=true;
                        }else{
                            if(compat.frozen_profile)cfg.profile=compat.frozen_profile;
                        }
                    }else{
                        rpc(presetQuery({operation:'translation_profile',project:cfg.project,profile:cfg.profile}));
                        state=rpc({operation:'translation_load',project:cfg.project});
                        previous=state.runs.length?state.runs[state.runs.length-1]:null;
                    }
                }else{
                    rpc(presetQuery({operation:'translation_profile',project:cfg.project,profile:cfg.profile}));
                    state=rpc({operation:'translation_load',project:cfg.project});
                    previous=state.runs.length?state.runs[state.runs.length-1]:null;
                }
            }
            if(previous && previous.streaming && state.profiles[state.profiles.length-1].revision!==previous.profile_revision)
                rpc({operation:'translation_stream_profile',project:cfg.project});
            var shared=[],sharedFailures=[],sharedTimings={pages:{},groups:{}},last=null;
            var previousId=previous&&previous.streaming?previous.id:null;
            var old=latestDraftLog(cfg.output,cfg.project,previousId);
            if(old){
                try{
                    var saved=MJSON.parse(MTA.read(old));
                    if(saved.run_id===previousId){
                        shared=saved.pages||[];sharedFailures=saved.translation_failures||[];
                        if(saved.timings){sharedTimings.pages=saved.timings.pages||{};sharedTimings.groups=saved.timings.groups||{};}
                    }
                }catch(_){}
            }
            cfg.chapterManaged=true;
            var protectedPages={};
            if(previousId)for(var p=0;p<files.length;p++){
                var pageName=decodeURI(files[p].name),entry=null,at=-1;
                for(var e=0;e<shared.length;e++)if(shared[e].page===pageName){entry=shared[e];at=e;break;}
                // An interrupted save may have published a receipt before the checkpoint.
                var stem=pageName.replace(/\.[^.]+$/, '').replace(/[\/:\x00-\x1f]/g, '_');
                var hasArtifact=false,primary=false,existingFiles={},formats=['pdf','psd','png','jpg'];
                if(entry&&entry.files&&(entry.integrity!=='preview'||cfg.chapterPreview))for(var ext in entry.files){
                    if(entry.files[ext]&&(new File(entry.files[ext])).exists)hasArtifact=true;
                }
                for(var f=0;f<formats.length;f++){
                    var outFile=cfg.output.fsName+'/'+stem+'.'+formats[f];
                    if((new File(outFile)).exists){primary=true;existingFiles[formats[f]]=outFile;}
                    if((new File(outFile+'.lettering.json')).exists)primary=true;
                }
                if(!hasArtifact&&!primary&&!recoverable['$'+pageName])continue;
                if(cfg.chapterPreview&&entry&&entry.integrity==='preview'&&entry.files&&
                   MTA.validOutput(entry.files.pdf)){
                    protectedPages['$'+pageName]=true;
                    continue;
                }
                var result=rpc(chapterRequest(cfg,previousId,files[p],cfg.chapterRender,'translation_output_inspect'));
                if(result.state==='verified'){
                    entry=entry||{page:pageName,review:result.review||[],manifest:result.manifest,engine:cfg.engine};
                    if(result.export_review){
                        for(var field in result.export_review)if(result.export_review.hasOwnProperty(field))
                            entry[field]=result.export_review[field];
                    }
                    if(result.review)entry.review=result.review;
                    if(result.manifest)entry.manifest=result.manifest;
                    delete entry.error;
                    entry.status='draft';entry.integrity='verified';entry.files=result.files;
                    if(result.files.psd && result.files.pdf && !cfg.chapterRender.pdfLayers)entry.review_file=result.files.psd;
                    entry.required=entry.mapped=result.required;
                }else{
                    entry=entry||{page:pageName,files:existingFiles};
                    entry.status='integrity_pending';entry.integrity='unverified';
                    entry.error=result.reason||'Output cũ cần đối soát trước khi xuất lại';
                    protectedPages['$'+pageName]=true;
                }
                if(at<0)shared.push(entry);else shared[at]=entry;
            }
            var size=(cfg.batchSize===1 || cfg.batchSize===2 || cfg.batchSize===4)?cfg.batchSize:
                (typeof defaultVolumeBatchSize!=='undefined' && defaultVolumeBatchSize===2?2:4);
            var preparedThrough=previous&&previous.streaming?Number(previous.max_page_ordinal||0):0;
            var count=0,batches=0;
            for(var start=cfg.startIndex||0;start<files.length;){
                if(cfg.sourceKey && MTA.sourceProjectKey(cfg.folder.fsName,MTA.volumeSourceFiles(cfg.folder,cfg.pageNames))!==cfg.sourceKey){
                    if(!cfg.reconcileSource)throw Error('Ảnh đầu vào đã thay đổi trong khi chạy; dừng để tránh ghép nhầm. Các PDF đã xuất vẫn được giữ.');
                    var updated=cfg.reconcileSource();cfg.sourceKey=updated.sourceKey;cfg.heavyPages=updated.heavyPages;
                    files=MTA.volumeSourceFiles(cfg.folder,cfg.pageNames);
                }
                // The export batch can shrink while the translation window stays aligned.
                var windowEnd=memoryBatchEnd(files,start,size===1?1:4-start%4,cfg.heavyPages);
                var end=Math.min(windowEnd,memoryBatchEnd(files,start,size,cfg.heavyPages)),indices=[],scanIndices=[];
                for(var i=start;i<end;i++){
                    var name=decodeURI(files[i].name),done=false;
                    for(var j=0;j<shared.length;j++)if(shared[j].page===name && volumePageFinished(shared[j]))done=true;
                    if(!done&&!protectedPages['$'+name])indices.push(i);
                }
                if(!indices.length){count+=end-start;start=end;continue;}
                scanIndices=indices.slice(0);
                for(var ahead=end;ahead<windowEnd;ahead++){
                    if(ahead<preparedThrough)continue;
                    var aheadName=decodeURI(files[ahead].name),finished=false;
                    for(var logged=0;logged<shared.length;logged++)if(shared[logged].page===aheadName&&volumePageFinished(shared[logged])){finished=true;break;}
                    if(!finished&&!protectedPages['$'+aheadName])scanIndices.push(ahead);
                }
                cfg.note('Nhóm trang '+(start+1)+'–'+end+'/'+files.length+': OCR → dịch → clean → xuất PDF…');
                var part={};for(var key in cfg)part[key]=cfg[key];
                part.indices=indices;part.scanIndices=scanIndices;part.streamLimit=windowEnd;part.sharedLog=shared;part.sharedFailures=sharedFailures;part.sharedTimings=sharedTimings;part.openReport=false;
                if(forceNewRun){part.forceNewRun=true;forceNewRun=false;}
                part.ordered=true;part.nextScanIndices=[];
                if(size>1 && windowEnd<files.length){
                    var nextEnd=memoryBatchEnd(files,windowEnd,4-windowEnd%4,cfg.heavyPages);
                    for(var ni=windowEnd;ni<nextEnd;ni++){
                        var nextName=decodeURI(files[ni].name),heavy=false;
                        for(var hp=0;hp<(cfg.heavyPages||[]).length;hp++)if(cfg.heavyPages[hp]===nextName){heavy=true;break;}
                        if(!heavy&&!protectedPages['$'+nextName])part.nextScanIndices.push(ni);
                    }
                }
                part.label='[Nhóm '+(start+1)+'–'+end+'/'+files.length+'] ';
                last=runVolume(part);shared=last.log;sharedFailures=last.failed;count+=indices.length;
                if(last.aborted)throw Error(volumeAbortMessage(last.abortReason));
                if(last.memoryYield){last.recycle=true;return last;}
                preparedThrough=Math.max(preparedThrough,last.preparedThrough||0);
                batches++;
                if(cfg.maxBatches && end<files.length && (batches>=cfg.maxBatches || end-start<size ||
                        memoryBatchEnd(files,end,size,cfg.heavyPages)-end<size)){
                    last.recycle=true;last.nextStart=end;return last;
                }
                start=end;
            }
            if(!last && previousId && shared.length){
                var remaining=[];for(var g=0;g<previous.groups.length;g++)if(previous.groups[g].status!=='completed')remaining.push(previous.groups[g].id);
                var logPath=rpc({operation:'translation_output_checkpoint',project:cfg.project,value:{
                    run_id:previousId,project:cfg.project,pages:shared,timings:sharedTimings,
                    translation_failures:sharedFailures,remaining_groups:remaining,blocked_source_ids:previous.blocked_ids||[]
                }}).path;
                old=new File(logPath);
            }
            if(!last && old){
                var result=rpc({operation:'translation_report',project:cfg.project,log:old.fsName,title:cfg.title});
                last={log:shared,logFile:old,failed:[],summary:result.summary,html:result.html};
            }
            if(!last)throw Error('Chưa tạo được kết quả.');
            last.pendingPages=volumePending(files,shared);
            if(last.html && cfg.openFinalReport!==false){try{(new File(last.html)).execute();}catch(_){}}
            return last;
        }

        // ---------- Rà soát nhanh: fix the few flagged bubbles without hunting through layers ----------
        // Items come from the report queue (urgent first). Each can be opened (page + layer selected),
        // re-lettered with edited text, nudged or resized, then marked done; progress is remembered.
        function latestDraftLog(folder,expectedProject,expectedRun){
            var logs=folder.exists?folder.getFiles('draft_*.json'):[];
            logs.sort(function(a,b){return b.modified.getTime()-a.modified.getTime();});
            if(!expectedProject)return logs.length?logs[0]:null;
            for(var i=0;i<logs.length;i++){
                try{var current=MJSON.parse(MTA.read(logs[i]));if(current.project===expectedProject && (!expectedRun || current.run_id===expectedRun))return logs[i];}catch(_){}
                var backup=new File(logs[i].fsName+'.bak');
                try{if(backup.exists){var saved=MJSON.parse(MTA.read(backup));if(saved.project===expectedProject && (!expectedRun || saved.run_id===expectedRun))return backup;}}catch(_){}
            }
            // A missing primary must not hide its surviving backup.
            var backups=folder.exists?folder.getFiles('draft_*.json.bak'):[];
            backups.sort(function(a,b){return b.modified.getTime()-a.modified.getTime();});
            for(var j=0;j<backups.length;j++){
                try{var orphan=MJSON.parse(MTA.read(backups[j]));if(orphan.project===expectedProject && (!expectedRun || orphan.run_id===expectedRun))return backups[j];}catch(_){}
            }
            return null;
        }
        var reviewDoc=null,reviewDocPath=null;
        // Save back to the file the page came from: a layered Photoshop PDF is saved as a layered PDF again.
        function reviewSave(doc){
            var name=String(doc.name);
            if(/\.pdf$/i.test(name)){var o=MTA.pdfSaveOptions({pdfLayers:true});doc.saveAs(doc.fullName,o,false,Extension.LOWERCASE);}
            else doc.save();
        }
        function reviewFocus(item){
            var itemFile=item.file||item.psd;
            if(!itemFile)throw Error('Mục này chưa có file Photoshop (trang chưa xuất được).');
            var f=new File(itemFile);if(!f.exists)throw Error('Không thấy file: '+itemFile);
            if(reviewDoc && reviewDocPath!==f.fsName){
                // Leave the previous page saved and closed so hundreds of pages do not pile up in memory.
                try{reviewSave(reviewDoc);reviewDoc.close(SaveOptions.DONOTSAVECHANGES);}catch(_){}
                reviewDoc=null;reviewDocPath=null;
            }
            var doc=null;
            for(var di=0;di<app.documents.length;di++){try{if(app.documents[di].fullName.fsName===f.fsName)doc=app.documents[di];}catch(_){}}
            if(!doc){doc=app.open(f);reviewDoc=doc;reviewDocPath=f.fsName;}
            app.activeDocument=doc;
            var layers=item.region?MTA.findRegionLayers(doc,item.region):{text:null,clean:null};
            if(layers.text)doc.activeLayer=layers.text;else if(layers.clean)doc.activeLayer=layers.clean;
            try{app.runMenuItem(charIDToTypeID('FtOn'));}catch(_){}
            return {doc:doc,text:layers.text,clean:layers.clean};
        }
        function reviewContext(item,chosenStyleId){
            var at=reviewFocus(item);
            if(!at.text)throw Error('Không tìm thấy layer chữ của '+item.region+'. Có thể bubble này chưa được chèn chữ.');
            if(!item.manifest)throw Error('Thiếu dữ liệu vùng chữ (manifest).');
            var data=MJSON.parse(MTA.read(new File(item.manifest))),region=null;
            for(var ri=0;ri<data.regions.length;ri++)if(data.regions[ri].id===item.region)region=data.regions[ri];
            if(!region)throw Error('Không tìm thấy vùng '+item.region+' trong dữ liệu trang.');
            var old=at.text,group=old.parent;
            if(!group || group.typename!=='LayerSet')throw Error('Layer chữ không nằm trong nhóm TYPESET.');
            var sidecar=new File((item.file||item.psd)+'.lettering.json'),snapshot=null;
            if(sidecar.exists){snapshot=MJSON.parse(MTA.read(sidecar));if(snapshot.schema!==1||!snapshot.options)throw Error('Dữ liệu style của trang không hợp lệ.');}
            var cfg=snapshot?MTAStyles.copy(snapshot.options):options(at.doc);
            if(cfg.styleProfile)cfg.styleProfile=MTAStyles.profile(cfg.styleProfile);
            cfg.autoLayout=true;
            var role=/\[(Ô VUÔNG)\]/.test(old.name)?'box':(/\[(HÉT)\]/.test(old.name)?'shout':'dialogue');
            cfg.fontRole=role;cfg.font=cfg.fonts[role];
            var prior=snapshot&&snapshot.regions&&snapshot.regions['$'+item.region];
            cfg.styleId=chosenStyleId===undefined?(prior&&prior.styleId||null):chosenStyleId;
            if(/AI PHỤC HỒI|CẦN CLEAN/.test(old.name))delete cfg.multiLobe;
            if(!cfg.styleProfile){
                // Legacy pages retain the font and basic typography already on the layer.
                cfg.font=old.textItem.font;cfg.tracking=old.textItem.tracking;cfg.fauxBold=old.textItem.fauxBold;cfg.fauxItalic=old.textItem.fauxItalic;
                try{cfg.textColor=[old.textItem.color.rgb.red,old.textItem.color.rgb.green,old.textItem.color.rgb.blue];}catch(_){}
            }
            return {at:at,old:old,group:group,region:region,options:cfg,sidecar:sidecar,snapshot:snapshot};
        }
        function reviewRelayout(item,newText,runId,project,chosenStyleId,lineCount){
            var context=reviewContext(item,chosenStyleId),at=context.at,old=context.old,cfg=context.options;
            cfg.lineCount=lineCount||0;
            var cut=old.name.indexOf(item.region+' |'),prefix=cut>0?old.name.substr(0,cut):'';
            var wasVisible=old.visible;
            var created=MTA.addBubbleText(at.doc,context.group,context.region,newText,cfg),placed=MTA.lastLayout();
            try{
                created.name=prefix+item.region+' | '+newText.substr(0,40).replace(/[\r\n]/g,' ');created.visible=wasVisible;
                if(/AI PHỤC HỒI/.test(old.name)){
                    var editablePdf=/\.pdf$/i.test(at.doc.name)||!!MTA.artInpaintStrokeGroup(old);
                    if(!MTA.addArtInpaintStroke(at.doc,created,Math.max(1,Math.min(4,at.doc.width.as('px')/480)),editablePdf))
                        throw Error('Không tạo được viền tương phản.');
                }
                // Keep the original layer until the new one has passed placement and the file saves.
                old.visible=false;reviewSave(at.doc);
            }catch(e){
                old.visible=wasVisible;
                try{
                    var owner=MTA.artInpaintStrokeGroup(created);
                    created.remove();
                    if(owner && !owner.layers.length)owner.remove();
                }catch(_){}
                throw Error('Chưa lưu file Photoshop (lỗi ở bước tạo layer / lưu lần 1): '+String(e.message||e));
            }
            try{
                old.remove();
            }catch(e){
                throw Error('Đã lưu file Photoshop ở lần 1 (layer mới đã lưu, layer cũ đang ẩn), nhưng xóa layer cũ thất bại và sidecar chưa cập nhật: '+String(e.message||e));
            }
            try{
                reviewSave(at.doc);
            }catch(e){
                throw Error('Đã lưu file Photoshop ở lần 1 (layer mới đã có trên đĩa), nhưng lưu lần 2 sau khi xóa layer cũ thất bại và sidecar chưa cập nhật. Layer mới vẫn còn trong tài liệu, có thể lưu lại hoặc thử lại an toàn: '+String(e.message||e));
            }
            var snapshot=context.snapshot||{schema:1,options:cfg,regions:{}};
            snapshot.regions=snapshot.regions||{};snapshot.regions['$'+item.region]={styleId:placed&&placed.styleId||null,text:newText,lineCount:lineCount||0,layout:placed&&placed.selection||null,renderedText:placed&&placed.content||null};
            try{
                MTA.writeCheckpoint(context.sidecar,MJSON.stringify(snapshot));
            }catch(e){
                throw Error('Đã lưu file Photoshop thành công với layer mới, nhưng ghi sidecar (.lettering.json) thất bại. Không mất layer đã sửa; cần đối soát hoặc thử lại: '+String(e.message||e));
            }
            // H0: layer relayout/save only updates Photoshop + sidecar and never approves meaning or lettering in the project.
            return {saved:true,sidecarSaved:true,styleId:placed&&placed.styleId||null,lineCount:lineCount||0,text:newText,renderedText:placed&&placed.content||null};
        }
        function openReview(expectedProject,reviewFolder){
            reviewFolder=reviewFolder||outputFolder;
            var logFile=latestDraftLog(reviewFolder,expectedProject);
            if(!logFile){alert('Chưa có kết quả để rà soát. Hãy chạy cả tập trước.');return;}
            var logData=MJSON.parse(MTA.read(logFile));
            var project=logData.project||(reviewFolder.fsName+'/project.json');
            var stateFile=new File(reviewFolder.fsName+'/review_state_'+(logData.run_id||'legacy')+'.json');
            var queue=rpc({operation:'review_queue',project:project,log:logFile.fsName,state:stateFile.fsName});
            var d=new Window('dialog','Rà soát nhanh');d.orientation='column';d.alignChildren='fill';
            var head=d.add('statictext',undefined,'');head.characters=88;
            var body=d.add('group');body.orientation='row';body.alignChildren='top';
            var list=body.add('listbox',undefined,[],{multiselect:false});list.preferredSize=[340,330];
            var right=body.add('group');right.orientation='column';right.alignChildren='fill';
            var why=right.add('statictext',undefined,'',{multiline:true});why.preferredSize=[420,62];
            right.add('statictext',undefined,'Câu đang chèn (sửa trực tiếp rồi bấm Áp dụng):');
            var textBox=right.add('edittext',undefined,'',{multiline:true,scrolling:true});textBox.preferredSize=[420,86];
            var styleTools=right.add('group');styleTools.add('statictext',undefined,'Style vùng này:');
            var reviewStyle=styleTools.add('dropdownlist',undefined,['Theo vai trò / tiền tố']);reviewStyle.selection=0;reviewStyle.preferredSize.width=255;
            var shapeTools=right.add('group'),suggestBtn=shapeTools.add('button',undefined,'Gợi ý xuống dòng');
            var variants=shapeTools.add('dropdownlist',undefined,[]);variants.preferredSize.width=265;
            var proposals=[],chosenProposal=null,reviewStyleIds=[null];
            var srcLine=right.add('statictext',undefined,'',{multiline:true});srcLine.preferredSize=[420,38];
            var row1=right.add('group');
            var openBtn=row1.add('button',undefined,'Mở trang và chọn layer');
            var applyBtn=row1.add('button',undefined,'Áp dụng lời sửa (chỉ layer)');
            applyBtn.helpTip='Chỉ dàn lại layer chữ, lưu file Photoshop và cập nhật sidecar. Không tự đánh dấu duyệt nghĩa hay duyệt bản rút gọn trong project.';
            var approvePanelBtn=row1.add('button',undefined,'Mở duyệt câu…');
            approvePanelBtn.helpTip='Mở đúng câu này trong panel Duyệt bản dịch để chủ động xác nhận bản dịch nghĩa hoặc duyệt bản rút gọn (lettering).';
            var row2=right.add('group');row2.add('statictext',undefined,'Chỉnh nhanh:');
            var bLeft=row2.add('button',undefined,'Trái'),bRight=row2.add('button',undefined,'Phải'),bUp=row2.add('button',undefined,'Lên'),bDown=row2.add('button',undefined,'Xuống');
            var bBig=row2.add('button',undefined,'Chữ to hơn'),bSmall=row2.add('button',undefined,'Chữ nhỏ hơn');
            var row3=right.add('group');
            var doneBtn=row3.add('button',undefined,'Đã ổn, mục tiếp theo');
            var skipLook=row3.add('button',undefined,'Bỏ qua các mục "nên xem"');
            var importFeedbackBtn=row3.add('button',undefined,'Nhập sửa tay…');
            importFeedbackBtn.helpTip='Đối soát danh sách bản sửa Photoshop / sidecar theo từng bóng, phân tách rõ Ghi nhận, Duyệt nghĩa và Duyệt lettering.';
            var msg=d.add('statictext',undefined,'',{multiline:true});msg.preferredSize=[760,40];
            var bottom=d.add('group');bottom.alignment='right';bottom.add('button',undefined,'Đóng',{name:'ok'});
            var shown=[];
            function current(){return list.selection?shown[list.selection.index]:null;}
            function refill(keepKey){
                var keep=keepKey,open=0,i,it,idx=0;
                list.removeAll();shown=[];
                for(i=0;i<queue.items.length;i++){it=queue.items[i];if(it.done)continue;open++;shown.push(it);
                    list.add('item',(it.severity==='fix'?'[SỬA] ':'[XEM] ')+'Trang '+it.page+(it.region?' · '+it.region:'')+' — '+(it.reasons[0]||''));
                    if(keep&&it.key===keep)idx=shown.length-1;}
                head.text=open?('Còn '+open+' mục cần rà soát. [SỬA] làm trước, [XEM] chỉ cần nhìn qua.'):'Hết rồi! Không còn mục nào cần rà soát.';
                if(shown.length){list.selection=Math.min(idx,shown.length-1);}else{why.text='';textBox.text='';srcLine.text='';}
            }
            function resetProposals(){proposals=[];chosenProposal=null;variants.removeAll();}
            function loadReviewStyles(it){
                reviewStyle.removeAll();reviewStyle.add('item','Theo vai trò / tiền tố');reviewStyleIds=[null];reviewStyle.selection=0;
                var file=new File((it.file||it.psd)+'.lettering.json'),snapshot=file.exists?MJSON.parse(MTA.read(file)):null;
                var profile=snapshot?snapshot.options.styleProfile:selectedStyleProfile(),prior=snapshot&&snapshot.regions&&snapshot.regions['$'+it.region];
                if(profile){profile=MTAStyles.profile(profile);for(var i=0;i<profile.styles.length;i++){reviewStyle.add('item',profile.styles[i].name);reviewStyleIds.push(profile.styles[i].id);if(prior&&prior.styleId===profile.styles[i].id)reviewStyle.selection=i+1;}}
                if(prior&&prior.text)textBox.text=prior.text;
            }
            function styleChoice(){return reviewStyleIds[reviewStyle.selection?reviewStyle.selection.index:0];}
            list.onChange=function(){var it=current();resetProposals();if(!it)return;why.text=it.reasons.join('\n');textBox.text=it.vi||'';srcLine.text=it.jp?'Gốc: '+it.jp:'';msg.text='';guard(function(){loadReviewStyles(it);});};
            reviewStyle.onChange=function(){resetProposals();};textBox.onChanging=function(){chosenProposal=null;};
            suggestBtn.onClick=function(){guard(function(){var it=current();if(!it)return;resetProposals();
                var context=reviewContext(it,styleChoice());
                proposals=MTA.suggestLayouts(context.at.doc,context.region,textBox.text,context.options);
                if(!proposals.length)throw Error('Không có phương án vừa vùng chữ. Hãy rút gọn hoặc đổi style.');
                for(var i=0;i<proposals.length;i++)variants.add('item',proposals[i].lines+' dòng · '+Math.round(proposals[i].size*10)/10+' px — '+proposals[i].text.replace(/\n/g,' / '));
                variants.selection=0;variants.onChange();
                msg.text='Đã chọn phương án ưu tiên trong '+proposals.length+' phương án. Bấm Áp dụng để đo lại và lưu; có thể chọn phương án khác.';
            });};
            variants.onChange=function(){if(!variants.selection)return;chosenProposal=proposals[variants.selection.index];textBox.text=chosenProposal.text;};
            function guard(fn){try{fn();}catch(e){msg.text='Lỗi: '+String(e.message||e);}}
            function layerStep(doc){return Math.max(2,Math.round(doc.width.as('px')/240));}
            function move(dx,dy){guard(function(){var it=current();if(!it)return;var at=reviewFocus(it);var l=at.text||at.clean;if(!l)throw Error('Không tìm thấy layer để chỉnh.');var k=layerStep(at.doc);l.translate(UnitValue(dx*k,'px'),UnitValue(dy*k,'px'));reviewSave(at.doc);msg.text='Đã chỉnh vị trí.';});}
            function scale(pct){guard(function(){var it=current();if(!it)return;var at=reviewFocus(it);if(!at.text)throw Error('Không tìm thấy layer chữ.');at.text.resize(pct,pct,AnchorPosition.MIDDLECENTER);reviewSave(at.doc);msg.text='Đã đổi cỡ chữ.';});}
            bLeft.onClick=function(){move(-1,0);};bRight.onClick=function(){move(1,0);};bUp.onClick=function(){move(0,-1);};bDown.onClick=function(){move(0,1);};
            bBig.onClick=function(){scale(106);};bSmall.onClick=function(){scale(94);};
            openBtn.onClick=function(){guard(function(){var it=current();if(!it)return;var at=reviewFocus(it);msg.text=at.text?'Đã mở trang và chọn layer chữ '+it.region+'.':'Đã mở trang (không thấy layer chữ riêng của vùng này).';});};
            applyBtn.onClick=function(){guard(function(){var it=current();if(!it)return;var t=textBox.text.replace(/^\s+|\s+$/g,'');if(!t)throw Error('Câu trống.');reviewRelayout(it,t,it.source_run_id||queue.run_id,it.source_project||project,styleChoice(),chosenProposal&&chosenProposal.text===t?chosenProposal.lines:0);it.vi=t;it._layerSaved=true;resetProposals();msg.text=it.segment_id?'Đã cập nhật layer, lưu file Photoshop và sidecar. Trạng thái duyệt trong project chưa đổi — dùng "Mở duyệt câu…" nếu muốn xác nhận nghĩa hoặc bản rút gọn.':'Đã cập nhật layer, lưu file Photoshop và sidecar (không đổi project).';});};
            approvePanelBtn.onClick=function(){guard(function(){var it=current();if(!it)return;var targetProject=it.source_project||project,targetRunId=it.source_run_id||queue.run_id;if(!it.segment_id||!targetRunId)throw Error('Mục này chưa gắn mã câu (segment_id) hoặc lượt dịch trong project để mở duyệt.');var draft=textBox.text.replace(/^\s+|\s+$/g,'');var outcome=openTranslationReview(targetProject,{runId:targetRunId,segmentId:it.segment_id,draftText:draft,fromLayerSaved:!!it._layerSaved});if(outcome&&outcome.action==='semantic')msg.text='Đã xác nhận bản dịch nghĩa trong project.';else if(outcome&&outcome.action==='lettering')msg.text='Đã duyệt bản rút gọn (lettering) trong project; trạng thái duyệt nghĩa được giữ nguyên.';else msg.text='Đã đóng panel duyệt câu; trạng thái duyệt trong project không thay đổi.';});};
            function markDone(items){
                var keys=[],i;for(i=0;i<items.length;i++){items[i].done=true;keys.push(items[i].key);}
                rpc({operation:'review_mark',state:stateFile.fsName,keys:keys,status:'done'});
            }
            doneBtn.onClick=function(){guard(function(){var it=current();if(!it)return;var at=null;if(reviewDoc){try{reviewSave(reviewDoc);}catch(_){}}markDone([it]);refill();});};
            skipLook.onClick=function(){guard(function(){var rest=[],i;for(i=0;i<queue.items.length;i++)if(!queue.items[i].done&&queue.items[i].severity!=='fix')rest.push(queue.items[i]);if(!rest.length){msg.text='Không có mục "nên xem" nào.';return;}markDone(rest);refill();});};
            importFeedbackBtn.onClick=function(){guard(function(){openFeedbackImporter({project:project,sidecarFolder:reviewFolder});});};
            refill();if(current())list.onChange();
            d.show();
            if(reviewDoc){try{reviewSave(reviewDoc);}catch(_){}}
        }
        function openTranslationReview(targetProject,opts){
            opts=opts||{};
            var data=rpc({operation:'translation_load',project:targetProject});
            if(!data.runs||!data.runs.length)throw Error('Chưa có lượt dịch');
            var run=null;
            if(opts.runId){
                for(var ri=0;ri<data.runs.length;ri++)if(data.runs[ri].id===opts.runId){run=data.runs[ri];break;}
                if(!run)throw Error('Không tìm thấy lượt dịch '+opts.runId+' trong project.');
            }else run=data.runs[data.runs.length-1];
            var rows=[],source={},owners={};
            for(var p=0;p<data.pages.length;p++)for(var s=0;s<data.pages[p].segments.length;s++)source[data.pages[p].segments[s].id]=data.pages[p].segments[s];
            for(var g=0;g<run.groups.length;g++)for(var j=0;j<run.groups[g].results.length;j++){rows.push(run.groups[g].results[j]);owners[run.groups[g].results[j].id]=run.groups[g].id;}
            if(!rows.length)throw Error('Chưa có bản dịch');
            var initialIndex=0;
            if(opts.segmentId){
                initialIndex=-1;
                for(var fi=0;fi<rows.length;fi++)if(rows[fi].id===opts.segmentId){initialIndex=fi;break;}
                if(initialIndex<0)throw Error('Không tìm thấy câu '+opts.segmentId+' trong lượt dịch '+run.id+'.');
            }
            var r=new Window('dialog','Duyệt bản dịch');r.orientation='column';r.alignChildren='fill';
            var list=r.add('listbox',undefined,[]);list.preferredSize=[700,180];
            for(var n=0;n<rows.length;n++)list.add('item',rows[n].id+' | '+rows[n].status+' ['+rows[n].flags.join(', ')+'] | '+rows[n].semantic_translation.substr(0,50));
            var jp=r.add('edittext',undefined,'',{multiline:true,readonly:true});jp.preferredSize=[700,60];
            var layerRef=null,copyToSemantic=null,copyToLettering=null,hasDraft=opts.draftText!==undefined&&opts.draftText!=='';
            if(hasDraft){
                r.add('statictext',undefined,'Chữ đang hiển thị trên layer (từ Rà soát nhanh — không tự ghi đè, chọn rõ hành động bên dưới):');
                layerRef=r.add('edittext',undefined,opts.draftText,{multiline:true,readonly:true});layerRef.preferredSize=[700,48];
                var draftActions=r.add('group');
                copyToSemantic=draftActions.add('button',undefined,'Chép chữ layer vào bản dịch nghĩa');
                copyToLettering=draftActions.add('button',undefined,'Chép chữ layer vào bản rút gọn');
            }
            var vi=r.add('edittext',undefined,'',{multiline:true,scrolling:true});vi.preferredSize=[700,80];
            r.add('statictext',undefined,'Bản rút gọn để chèn (chỉ dùng sau khi duyệt):');
            var lettering=r.add('edittext',undefined,'',{multiline:true,scrolling:true});lettering.preferredSize=[700,60];
            var buttons=r.add('group');buttons.add('statictext',undefined,'Điểm thủ công (1–5, tùy chọn):');var score=buttons.add('edittext',undefined,'');score.characters=3;var approve=buttons.add('button',undefined,'Lưu và xác nhận câu');var qa=buttons.add('button',undefined,'QA nhóm (dùng API)');buttons.add('button',undefined,'Đóng',{name:'cancel'});
            var approveLettering=buttons.add('button',undefined,'Duyệt bản rút gọn');
            var visualActions=r.add('group');
            var visualQA=visualActions.add('button',undefined,'Visual QA · Rà vùng nghi ngờ… (Beta)');
            var visualFull=visualActions.add('button',undefined,'Visual QA · Rà cả trang…');
            visualQA.helpTip='Dùng OCR và bản dịch đã lưu. Xem đề xuất rồi tự xác nhận từng câu.';
            visualQA.onClick=function(){reviewVisual(true);};
            visualFull.onClick=function(){reviewVisual(false);};
            function reviewVisual(focused){
                if(!list.selection)return;
                try{
                    var row=rows[list.selection.index];
                    if(vi.text!==row.semantic_translation)throw Error('Ô dịch đang có thay đổi chưa lưu. Kiểm tra bản đã lưu trước khi dùng Visual QA.');
                    var req={operation:'translation_visual_qa_preview',project:targetProject,run_id:run.id,segment_id:row.id,focused:focused};
                    var plan=rpc(req).data;
                    if(plan.skipped){alert('Chưa có cờ cần rà trên trang. Có thể chọn Rà cả trang.');return;}
                    if(!plan.cached&&!confirm('Gửi '+(focused?'ảnh vùng nghi ngờ có lề ngữ cảnh':'ảnh toàn trang')+' '+plan.page_id+
                        ', OCR và '+plan.count+'/'+plan.page_count+' câu dịch đã lưu đến '+plan.endpoint+' ('+plan.model+')?\n'+
                        'Ngữ cảnh đi kèm · '+MJSON.stringify(plan.context_counts)+'\nMột lượt API có thể tính phí. Chỉ tạo gợi ý.'))return;
                    req.operation='translation_visual_qa';req.key=plan.key;req.image_sha256=plan.image_sha256;req.allow_images=!plan.cached;
                    var result=rpc(req).data;
                    result.issues=result.issues.concat(result.listener_checks);
                    if(!result.issues.length){alert('Visual QA chưa phát hiện lỗi rõ ràng trên '+plan.count+' vùng. Vẫn cần duyệt bản dịch.');return;}
                    var dialog=new Window('dialog','Visual QA · '+plan.page_id+(result.cached?' · Cache':''));
                    dialog.alignChildren='fill';
                    var choices=dialog.add('listbox',undefined,[]);choices.preferredSize=[630,130];
                    var detail=dialog.add('edittext',undefined,'',{multiline:true,readonly:true,scrolling:true});detail.preferredSize=[630,235];
                    var actions=dialog.add('group'),copy=actions.add('button',undefined,'Chép gợi ý vào ô dịch');
                    actions.add('button',undefined,'Đóng',{name:'cancel'});
                    var labels={meaning:'Nghĩa',action:'Hành động',subject:'Chủ thể',listener:'Người nghe',ocr:'Kiểm OCR',
                        local_listener:'Rà người nghe tại máy',local_ocr:'Đối chiếu OCR tại máy',local_memory:'Rà dữ kiện tại máy'};
                    for(var i=0;i<result.issues.length;i++){
                        var item=result.issues[i],types=[];
                        for(var j=0;j<item.kinds.length;j++)types.push(labels[item.kinds[j]]);
                        choices.add('item',item.region_id+' · '+types.join(', ')+(item.warnings.length?' · Cần đối chiếu':''));
                    }
                    choices.onChange=function(){
                        if(!choices.selection)return;
                        var x=result.issues[choices.selection.index];
                        var localCheck=x.kinds[0].indexOf('local_')===0;
                        detail.text=(x.warnings.length?x.warnings.join('\n')+'\n\n':'')+
                            source[x.segment_id].jp+'\n\nBản đã lưu · '+x.draft+
                            (localCheck?'\n\nKiểm tra tại máy · ':'\n\nNhận xét của model · ')+x.why+
                            (localCheck?'':'\n\n'+(x.fix?'Đề xuất · '+x.fix:'Kiểm lại OCR trên ảnh trước khi dịch lại.'));
                        copy.enabled=!!x.fix&&!x.warnings.length;
                    };
                    copy.onClick=function(){
                        if(!choices.selection)return;
                        var x=result.issues[choices.selection.index];
                        if(!x.fix||x.warnings.length)return;
                        for(var i=0;i<rows.length;i++)if(rows[i].id===x.segment_id&&rows[i].semantic_translation===x.draft){
                            list.selection=i;list.onChange();vi.text=x.fix;dialog.close();return;
                        }
                        alert('Bản dịch đã thay đổi. Hãy mở lại cửa sổ duyệt.');
                    };
                    choices.selection=0;choices.onChange();dialog.show();
                }catch(e){alert(e.message);}
            };
            qa.helpTip='Gợi ý độc lập cùng provider, có thể vẫn sai hoặc trùng thiên lệch; không tự sửa bản dịch.';
            var lastAction=null,lastError=null;
            function syncDraftButtons(row){
                if(!hasDraft)return;
                var sameRow=!opts.segmentId||(row&&row.id===opts.segmentId);
                copyToSemantic.enabled=sameRow;copyToLettering.enabled=sameRow;
            }
            if(hasDraft){
                copyToSemantic.onClick=function(){if(!list.selection)return;var row=rows[list.selection.index];if(opts.segmentId&&row.id!==opts.segmentId)return;vi.text=opts.draftText;};
                copyToLettering.onClick=function(){if(!list.selection)return;var row=rows[list.selection.index];if(opts.segmentId&&row.id!==opts.segmentId)return;lettering.text=opts.draftText;};
            }
            list.onChange=function(){if(!list.selection)return;var row=rows[list.selection.index];jp.text=source[row.id]?source[row.id].jp:'';if(row.source_evidence)jp.text+='\nVision gợi ý (chưa xác nhận): '+row.source_evidence.main_text+'\nFurigana: '+MJSON.stringify(row.source_evidence.furigana);vi.text=row.semantic_translation;lettering.text=row.lettering_translation||'';syncDraftButtons(row);};
            approve.onClick=function(){try{if(!list.selection)return;var row=rows[list.selection.index];rpc({operation:'translation_accept',project:targetProject,run_id:run.id,edits:[{id:row.id,text:vi.text,quality_score:score.text?Number(score.text):null}]});row.semantic_translation=vi.text;row.status='human_approved';row.lettering_translation='';row.lettering_status='';lettering.text='';list.selection.text=row.id+' | đã duyệt | '+vi.text.substr(0,50);lastAction='semantic';lastError=null;}catch(e){lastError=String(e.message||e);alert((opts.fromLayerSaved?'File Photoshop vẫn giữ layer đã lưu; xác nhận bản dịch nghĩa trong project thất bại (cần đối soát): ':'')+lastError);}};
            approveLettering.onClick=function(){try{if(!list.selection)return;var row=rows[list.selection.index];rpc({operation:'translation_approve_lettering',project:targetProject,run_id:run.id,segment_id:row.id,text:lettering.text});row.lettering_translation=lettering.text;row.lettering_status='human_approved';lastAction='lettering';lastError=null;alert('Đã duyệt bản rút gọn; bản đầy đủ vẫn được giữ.');}catch(e){lastError=String(e.message||e);alert((opts.fromLayerSaved?'File Photoshop vẫn giữ layer đã lưu; duyệt bản rút gọn trong project thất bại (cần đối soát): ':'')+lastError);}};
            qa.onClick=function(){try{if(!list.selection)return;var row=rows[list.selection.index];var q=rpc({operation:'translation_review_group',project:targetProject,run_id:run.id,group_id:owners[row.id]}).data;alert('QA chỉ gợi ý, hãy đối chiếu nguồn:\n'+MJSON.stringify(q.issues));}catch(e){alert(e.message);}};
            list.selection=initialIndex;list.onChange();r.show();
            return {action:lastAction,error:lastError,runId:run.id,segmentId:list.selection?rows[list.selection.index].id:null};
        }
        function openFeedbackImporter(opts){
            opts=opts||{};
            var discovery=null,batchPath=opts.batchPath||null,sidecars=opts.sidecars||null;
            if(batchPath){
                discovery=rpc({operation:'feedback_discover',batch_path:batchPath});
            }else if(sidecars&&sidecars.length){
                discovery=rpc({operation:'feedback_discover',project:opts.project,sidecars:sidecars,series:opts.series||'',volume:opts.volume||''});
            }else{
                var picked=File.openDialog('Chọn tệp danh sách đối soát (.json) — nhấn Cancel để quét sidecar thư mục hiện tại','*.json');
                if(picked){
                    batchPath=picked.fsName;
                    discovery=rpc({operation:'feedback_discover',batch_path:batchPath});
                }else if(opts.project&&opts.sidecarFolder){
                    var sf=opts.sidecarFolder instanceof Folder?opts.sidecarFolder:new Folder(opts.sidecarFolder);
                    var foundSc=sf.exists?sf.getFiles('*.lettering.json'):[],scPaths=[],si;
                    for(si=0;si<foundSc.length;si++)if(foundSc[si] instanceof File)scPaths.push(foundSc[si].fsName);
                    if(!scPaths.length)throw Error('Không tìm thấy tệp .lettering.json nào để đối soát.');
                    discovery=rpc({operation:'feedback_discover',project:opts.project,sidecars:scPaths,series:opts.series||'',volume:opts.volume||''});
                }else return null;
            }
            var allItems=[],ci,cands=discovery.candidates||[],confs=discovery.conflicts||[];
            for(ci=0;ci<cands.length;ci++)allItems.push(cands[ci]);
            for(ci=0;ci<confs.length;ci++)allItems.push(confs[ci]);
            if(!allItems.length)throw Error('Danh sách đối soát trống.');

            var receiptDir=opts.receiptDir||(outputFolder?outputFolder.fsName+'/feedback_receipts':(root.fsName+'/work/feedback_receipts'));
            var pendingReceipts=[],localState={},lockedTexts={jp:'',current:'',tech:''},techExpanded=false;
            var d=new Window('dialog','Đối soát phản hồi Photoshop (P2) — '+MTA.uiVersion);d.orientation='column';d.alignChildren='fill';d.spacing=8;d.margins=12;
            function applyTextStyle(ctrl,fgRgba,bgRgba,ptSize,bold){
                try{
                    if(!ctrl||!ctrl.graphics)return;
                    var g=ctrl.graphics;
                    if(fgRgba&&g.newPen)g.foregroundColor=g.newPen(g.PenType.SOLID_COLOR,fgRgba,1);
                    if(bgRgba&&g.newBrush)g.backgroundColor=g.newBrush(g.BrushType.SOLID_COLOR,bgRgba);
                    if(ptSize&&typeof ScriptUI!=='undefined'&&ScriptUI.newFont){
                        var styleConst=bold&&ScriptUI.FontStyle?ScriptUI.FontStyle.BOLD:(ScriptUI.FontStyle?ScriptUI.FontStyle.REGULAR:'REGULAR');
                        g.font=ScriptUI.newFont('dialog',styleConst,ptSize);
                    }
                }catch(_){}
            }
            function lockEditText(box,key){
                box.onChanging=function(){if(box.text!==lockedTexts[key])box.text=lockedTexts[key];};
            }
            function summarizeDiff(beforeStr,afterStr){
                var a=String(beforeStr||'').replace(/^\s+|\s+$/g,''),b=String(afterStr||'').replace(/^\s+|\s+$/g,'');
                if(!a&&!b)return 'Khác biệt: (cả hai đều trống)';
                if(a===b)return 'Khác biệt: Nội dung trùng khớp hoàn toàn (chỉ đối chiếu trạng thái duyệt).';
                var ta=a?a.split(/\s+/):[],tb=b?b.split(/\s+/):[];
                var pre=0;while(pre<ta.length&&pre<tb.length&&ta[pre]===tb[pre])pre++;
                var suf=0;while(suf<(ta.length-pre)&&suf<(tb.length-pre)&&ta[ta.length-1-suf]===tb[tb.length-1-suf])suf++;
                var rem=ta.slice(pre,ta.length-suf).join(' '),add=tb.slice(pre,tb.length-suf).join(' ');
                return 'Thay đổi:  [− '+(rem||'(trống)')+']   →   [+ '+(add||'(trống)')+']';
            }

            var topBar=d.add('group');topBar.orientation='row';topBar.alignChildren='center';topBar.spacing=10;
            topBar.add('statictext',undefined,'Lọc:');
            var filterDrop=topBar.add('dropdownlist',undefined,['Tất cả ('+allItems.length+')','Candidate ('+cands.length+')','Conflict ('+confs.length+')']);
            filterDrop.selection=0;filterDrop.preferredSize.width=170;
            topBar.add('statictext',undefined,'Người duyệt:');
            var reviewerBox=topBar.add('edittext',undefined,opts.reviewer||'editor');reviewerBox.characters=14;
            applyTextStyle(reviewerBox,[0.96,0.96,0.96,1],[0.18,0.18,0.22,1],12,false);
            var reconcileBtn=topBar.add('button',undefined,'Đối soát biên nhận (Reconcile)');
            reconcileBtn.helpTip='Khớp lại các biên nhận đang pending với quyết định đã lưu trong project sau khi gặp lỗi hoặc crash.';

            var progRow=d.add('group');progRow.orientation='row';progRow.alignChildren='center';progRow.spacing=10;
            var progBar=progRow.add('progressbar',undefined,0,allItems.length);progBar.preferredSize=[260,12];
            var headStats=progRow.add('statictext',undefined,'');headStats.preferredSize=[680,18];
            applyTextStyle(headStats,[0.94,0.96,1.0,1],null,12,true);

            var body=d.add('group');body.orientation='row';body.alignChildren='top';body.spacing=12;
            var list=body.add('listbox',undefined,[],{multiselect:false});list.preferredSize=[275,560];
            applyTextStyle(list,[0.95,0.95,0.95,1],null,12,false);

            var right=body.add('group');right.orientation='column';right.alignChildren='fill';right.spacing=6;right.preferredSize=[680,560];
            var metaLine=right.add('statictext',undefined,'',{multiline:true});metaLine.preferredSize=[670,22];
            applyTextStyle(metaLine,[0.95,0.97,1.0,1],null,12,true);

            var cropRow=right.add('group');cropRow.orientation='row';cropRow.alignChildren='top';cropRow.spacing=10;
            var cropWrap=cropRow.add('panel',undefined,'Ảnh crop tiếng Nhật');cropWrap.orientation='column';cropWrap.alignChildren='center';cropWrap.preferredSize=[350,210];cropWrap.margins=6;
            var cropPic=cropWrap.add('image',undefined);cropPic.preferredSize=[330,185];
            var cropInfo=cropRow.add('group');cropInfo.orientation='column';cropInfo.alignChildren='fill';cropInfo.spacing=6;
            var jpLabel=cropInfo.add('statictext',undefined,'Nguồn tiếng Nhật (chỉ đọc):');
            applyTextStyle(jpLabel,[0.9,0.92,0.96,1],null,11,true);
            var jpBox=cropInfo.add('edittext',undefined,'',{multiline:true,scrolling:true});jpBox.preferredSize=[315,126];
            applyTextStyle(jpBox,[0.97,0.97,0.97,1],[0.13,0.14,0.17,1],13,false);
            lockEditText(jpBox,'jp');
            var reasonLine=cropInfo.add('statictext',undefined,'',{multiline:true});reasonLine.preferredSize=[315,38];
            applyTextStyle(reasonLine,[0.86,0.94,1.0,1],null,11,false);
            var openSourceBtn=cropInfo.add('button',undefined,'Mở vùng nguồn trong Photoshop');
            openSourceBtn.helpTip='Mở đúng file PDF/PSD nguồn trong Photoshop và chọn đúng layer bóng thoại này.';

            var curLabel=right.add('statictext',undefined,'Bản dịch hiện tại trong project (chỉ đọc):');
            applyTextStyle(curLabel,[0.92,0.94,0.98,1],null,12,true);
            var currentBox=right.add('edittext',undefined,'',{multiline:true,scrolling:true});currentBox.preferredSize=[670,74];
            applyTextStyle(currentBox,[0.98,0.98,0.98,1],[0.13,0.14,0.17,1],14,false);
            lockEditText(currentBox,'current');

            var diffLine=right.add('statictext',undefined,'',{multiline:true});diffLine.preferredSize=[670,34];
            applyTextStyle(diffLine,[1.0,0.88,0.45,1],null,12,true);

            var afterLabel=right.add('statictext',undefined,'Bản dịch sau khi sửa Photoshop (có thể tinh chỉnh rồi chọn nút duyệt bên dưới):');
            applyTextStyle(afterLabel,[0.92,0.94,0.98,1],null,12,true);
            var afterBox=right.add('edittext',undefined,'',{multiline:true,scrolling:true});afterBox.preferredSize=[670,84];
            applyTextStyle(afterBox,[1.0,1.0,1.0,1],[0.17,0.19,0.23,1],14,false);

            var conflictBox=right.add('statictext',undefined,'',{multiline:true});conflictBox.preferredSize=[670,24];
            applyTextStyle(conflictBox,[1.0,0.68,0.58,1],null,12,true);

            var techHeader=right.add('group');techHeader.orientation='row';techHeader.alignChildren='center';
            var techToggle=techHeader.add('button',undefined,'▸ Thông tin kỹ thuật (revision / hash)');
            techToggle.preferredSize=[260,22];
            var heldBadge=techHeader.add('statictext',undefined,'');heldBadge.preferredSize=[390,20];
            applyTextStyle(heldBadge,[0.82,0.88,0.96,1],null,11,false);
            var evidenceBox=right.add('edittext',undefined,'',{multiline:true,scrolling:true});evidenceBox.preferredSize=[670,64];
            applyTextStyle(evidenceBox,[0.92,0.94,0.96,1],[0.12,0.13,0.15,1],11,false);
            lockEditText(evidenceBox,'tech');
            evidenceBox.visible=false;evidenceBox.maximumSize=[1000,0];

            var actRow1=right.add('group');actRow1.orientation='row';actRow1.spacing=8;
            var recordBtn=actRow1.add('button',undefined,'Chỉ ghi nhận');
            recordBtn.helpTip='Lưu biên bản đối soát vào project; KHÔNG đổi bản dịch hay trạng thái human_approved.';
            var approveSemBtn=actRow1.add('button',undefined,'Duyệt nghĩa');
            approveSemBtn.helpTip='Cập nhật bản dịch nghĩa trong project, ghi lịch sử và đánh dấu human_approved (xóa lettering cũ nếu có).';
            var approveLetBtn=actRow1.add('button',undefined,'Duyệt lettering');
            approveLetBtn.helpTip='Chỉ duyệt câu hiển thị/rút gọn để chèn chữ; giữ nguyên bản dịch nghĩa và trạng thái duyệt nghĩa.';
            var skipBtn=actRow1.add('button',undefined,'Bỏ qua');
            skipBtn.helpTip='Chuyển sang câu tiếp theo mà không ghi gì vào project.';
            var prevBtn=actRow1.add('button',undefined,'← Câu trước');
            var nextBtn=actRow1.add('button',undefined,'Câu tiếp →');

            var helpLegend=right.add('statictext',undefined,'• Chỉ ghi nhận: lưu biên bản, không đổi dịch   |   • Duyệt nghĩa: chốt bản dịch & human_approved   |   • Duyệt lettering: chỉ chốt chữ chèn, giữ nguyên nghĩa   |   • Bỏ qua: không ghi project',{multiline:true});
            helpLegend.preferredSize=[670,28];
            applyTextStyle(helpLegend,[0.82,0.86,0.92,1],null,11,false);

            var statusLine=d.add('statictext',undefined,'Sẵn sàng đối soát. Chọn rõ nút hành động cho từng bóng.',{multiline:true});statusLine.preferredSize=[955,34];
            applyTextStyle(statusLine,[0.74,0.98,0.78,1],null,12,true);
            var bottom=d.add('group');bottom.alignment='right';bottom.add('button',undefined,'Đóng',{name:'ok'});

            var shown=[];
            function listIndex(arr,val){for(var li=0;li<arr.length;li++)if(arr[li]===val)return li;return -1;}
            function isNonApprovable(it){
                var cs=it.conflicts||[],k;
                for(k=0;k<cs.length;k++)if(cs[k]==='ambiguous_metadata'||cs[k]==='layer_mismatch'||cs[k]==='deletion'||cs[k]==='missing_result')return true;
                return !it.segment_id||!it.run_id||!it.source_revision;
            }
            function itemTag(it){
                var st=localState[it.candidate_id];
                var q=(it.queue==='conflict')?'[XUNG ĐỘT] ':'[ỨNG VIÊN] ';
                var suffix=st?(' ['+st.label+']'):'';
                if(it.held_out)suffix+=' [HELD-OUT]';
                return q+'V'+(it.volume||'?')+' · '+it.page+' · '+it.region_id+suffix;
            }
            function currentItem(){return list.selection?shown[list.selection.index]:null;}
            function targetProjectFor(it){return it.project||opts.project;}
            function refreshHeader(){
                var doneCount=0,skippedCount=0,savedCount=0,reconcileCount=pendingReceipts.length,k;
                for(k in localState){
                    if(!localState[k])continue;
                    if(localState[k].done)doneCount++;
                    if(localState[k].label==='BỎ QUA')skippedCount++;
                    else if(localState[k].done)savedCount++;
                }
                var pct=allItems.length?Math.round(doneCount*100/allItems.length):0;
                try{progBar.value=doneCount;}catch(_){}
                headStats.text='Tiến độ: '+doneCount+'/'+allItems.length+' ('+pct+'%) · Đã ghi: '+savedCount+' · Bỏ qua: '+skippedCount+' · Pending reconcile: '+reconcileCount+' · Đang lọc: '+shown.length+' (Cand '+cands.length+' / Conf '+confs.length+')';
            }
            function rebuildList(keepId){
                var mode=filterDrop.selection?filterDrop.selection.index:0,i,it,sel=0;
                list.removeAll();shown=[];
                for(i=0;i<allItems.length;i++){
                    it=allItems[i];
                    if(mode===1&&it.queue!=='candidate')continue;
                    if(mode===2&&it.queue!=='conflict')continue;
                    if(keepId&&it.candidate_id===keepId)sel=shown.length;
                    shown.push(it);
                    list.add('item',itemTag(it));
                }
                refreshHeader();
                if(shown.length){list.selection=Math.min(sel,shown.length-1);list.onChange();}
                else{metaLine.text='';lockedTexts.jp='';jpBox.text='';lockedTexts.current='';currentBox.text='';afterBox.text='';diffLine.text='';lockedTexts.tech='';evidenceBox.text='';conflictBox.text='';}
            }
            function loadCrop(it){
                try{
                    var proj=targetProjectFor(it);
                    if(proj&&it.segment_id&&typeof ScriptUI!=='undefined'&&ScriptUI.newImage){
                        var info=rpc({operation:'translation_ocr_crop',project:proj,segment_id:it.segment_id}).data;
                        if(info&&info.crop&&(new File(info.crop)).exists){
                            var img=ScriptUI.newImage(new File(info.crop));
                            cropPic.image=img;
                            if(img&&img.size&&img.size[0]>0&&img.size[1]>0){
                                var iw=Number(img.size[0]),ih=Number(img.size[1]),maxW=330,maxH=185;
                                var sc=Math.min(maxW/iw,maxH/ih,1.5);
                                var nw=Math.max(24,Math.round(iw*sc)),nh=Math.max(24,Math.round(ih*sc));
                                cropPic.preferredSize=[nw,nh];
                                try{cropPic.size=[nw,nh];}catch(_){}
                                try{d.layout.layout(true);}catch(_){}
                            }
                            return;
                        }
                    }
                }catch(_){}
            }
            function setTechExpanded(expanded){
                techExpanded=!!expanded;
                techToggle.text=(techExpanded?'▾ ':'▸ ')+'Thông tin kỹ thuật (revision / hash)';
                evidenceBox.visible=techExpanded;
                evidenceBox.maximumSize=techExpanded?[1000,120]:[1000,0];
                evidenceBox.preferredSize=techExpanded?[670,64]:[670,0];
                try{d.layout.layout(true);}catch(_){}
            }
            function renderItem(it){
                if(!it)return;
                metaLine.text='Vol '+(it.volume||'?')+'  ·  Trang '+it.page+'  ·  Vùng '+it.region_id+'  ·  Segment: '+(it.segment_id||'thiếu')+'  ·  Nguồn: '+(it.origin_id||it.origin_kind||'');
                lockedTexts.jp='JP: '+(it.jp||'(chưa có)')+(it.raw_ocr?('\nOCR gốc: '+it.raw_ocr):'');
                jpBox.text=lockedTexts.jp;
                reasonLine.text=it.reason?('Lý do sửa: '+it.reason):'Lý do sửa: (không ghi lý do)';
                var curInfo='['+(it.project_status||'chưa rõ')+'] '+(it.project_semantic||'(trống)');
                if(it.project_lettering)curInfo+='\nLettering ['+(it.project_lettering_status||'')+']: '+it.project_lettering;
                lockedTexts.current=curInfo;
                currentBox.text=curInfo;
                afterBox.text=it.after!==undefined&&it.after!==null?String(it.after):'';
                diffLine.text=summarizeDiff(it.project_semantic||it.old||'',afterBox.text);
                heldBadge.text='Bucket: '+(it.status_bucket||'')+'  |  Held-out: '+(it.held_out?'CÓ (không vào corpus)':'không');
                lockedTexts.tech='Run: '+(it.run_id||'thiếu')+' | Source rev: '+(it.source_revision||'thiếu')+' | Profile rev: '+(it.profile_revision!==undefined?it.profile_revision:'?')+
                    '\nEvidence hash: '+(it.evidence_hash||'')+' | Candidate: '+(it.candidate_id||'')+
                    (it.font?('\nFont/Size: '+it.font+' ('+(it.old_size||'?')+' → '+(it.new_size||'?')+')'):'')+
                    (it.manifest?('\nManifest: '+it.manifest):'');
                evidenceBox.text=lockedTexts.tech;
                var cs=it.conflicts||[];
                if(cs.length){
                    conflictBox.text='⚠ Xung đột: '+cs.join(', ')+(it.ambiguity_reasons&&it.ambiguity_reasons.length?' ('+it.ambiguity_reasons.join(', ')+')':'');
                    applyTextStyle(conflictBox,[1.0,0.62,0.52,1],null,12,true);
                }else{
                    conflictBox.text='✓ Không có xung đột chặn — sẵn sàng chọn hành động duyệt.';
                    applyTextStyle(conflictBox,[0.64,0.95,0.72,1],null,12,true);
                }
                var blocked=isNonApprovable(it);
                approveSemBtn.enabled=!blocked;
                approveLetBtn.enabled=!blocked;
                recordBtn.enabled=!!(it.segment_id&&it.run_id&&targetProjectFor(it));
                openSourceBtn.enabled=!!(it.output_pdf||it.source_pdf);
                loadCrop(it);
            }
            afterBox.onChanging=function(){var it=currentItem();if(it)diffLine.text=summarizeDiff(it.project_semantic||it.old||'',afterBox.text);};
            techToggle.onClick=function(){setTechExpanded(!techExpanded);};
            function safeGuard(fn){try{fn();}catch(e){statusLine.text='Lỗi / cần đối soát: '+String(e.message||e);}}
            function stepBy(delta){
                if(!shown.length||!list.selection)return;
                var nextIdx=list.selection.index+delta;
                if(nextIdx>=0&&nextIdx<shown.length){list.selection=nextIdx;list.onChange();}
            }
            function commitIntent(intent){
                var it=currentItem();if(!it)return;
                var proj=targetProjectFor(it);
                if(!proj)throw Error('Thiếu đường dẫn project cho ứng viên này.');
                var rev=reviewerBox.text.replace(/^\s+|\s+$/g,'');
                if(!rev)throw Error('Hãy nhập tên người duyệt trước khi ghi quyết định.');
                var edited=afterBox.text;
                if((intent==='approve_semantic'||intent==='approve_lettering')&&!edited.replace(/^\s+|\s+$/g,''))throw Error('Không thể duyệt câu rỗng hoặc thao tác xóa.');
                var receiptFile=receiptDir+'/'+it.candidate_id+'_'+intent+'.json';
                var payload={
                    operation:'feedback_apply_decision',
                    project:proj,
                    receipt_path:receiptFile,
                    decision:{
                        candidate_id:it.candidate_id,
                        run_id:it.run_id,
                        segment_id:it.segment_id,
                        region_id:it.region_id,
                        volume:it.volume,
                        intent:intent,
                        reviewer:rev,
                        evidence_hash:it.evidence_hash,
                        text:edited,
                        expected_source_revision:it.source_revision,
                        expected_profile_revision:it.profile_revision,
                        expected_manifest:it.manifest,
                        expected_semantic:it.project_semantic,
                        expected_status:it.project_status,
                        expected_lettering:it.project_lettering||'',
                        expected_lettering_status:it.project_lettering_status||'',
                        conflicts:it.conflicts||[]
                    }
                };
                if(listIndex(pendingReceipts,receiptFile)<0)pendingReceipts.push(receiptFile);
                try{
                    var res=rpc(payload);
                    if(intent==='approve_semantic'){it.project_semantic=edited;it.project_status='human_approved';it.project_lettering=null;it.project_lettering_status=null;}
                    else if(intent==='approve_lettering'){it.project_lettering=edited;it.project_lettering_status='human_approved';}
                    localState[it.candidate_id]={done:true,label:intent==='approve_semantic'?'DUYỆT NGHĨA':(intent==='approve_lettering'?'DUYỆT LETTERING':'ĐÃ GHI NHẬN'),decision_id:res.decision_id};
                    var rmIdx=listIndex(pendingReceipts,receiptFile);if(rmIdx>=0)pendingReceipts.splice(rmIdx,1);
                    list.selection.text=itemTag(it);
                    renderItem(it);
                    refreshHeader();
                    statusLine.text='Đã ghi thành công ('+intent+(res.idempotent?' · idempotent, không trùng history':'')+', decision='+res.decision_id+(res.held_out?' · HELD-OUT, corpus_eligible=false':'')+').';
                }catch(applyErr){
                    localState[it.candidate_id]={done:false,label:'CẦN RECONCILE'};
                    list.selection.text=itemTag(it);
                    refreshHeader();
                    statusLine.text='Cần reconcile / ghi thất bại: '+String(applyErr.message||applyErr)+' — Biên nhận: '+receiptFile+'. Bấm "Đối soát biên nhận (Reconcile)" hoặc thử lại.';
                }
            }
            list.onChange=function(){renderItem(currentItem());};
            filterDrop.onChange=function(){var cur=currentItem();rebuildList(cur?cur.candidate_id:null);};
            prevBtn.onClick=function(){stepBy(-1);};
            nextBtn.onClick=function(){stepBy(1);};
            skipBtn.onClick=function(){var it=currentItem();if(!it)return;localState[it.candidate_id]={done:true,label:'BỎ QUA'};list.selection.text=itemTag(it);refreshHeader();statusLine.text='Đã bỏ qua '+it.region_id+' (không thay đổi project).';stepBy(1);};
            recordBtn.onClick=function(){safeGuard(function(){commitIntent('record_only');});};
            approveSemBtn.onClick=function(){safeGuard(function(){commitIntent('approve_semantic');});};
            approveLetBtn.onClick=function(){safeGuard(function(){commitIntent('approve_lettering');});};
            openSourceBtn.onClick=function(){safeGuard(function(){var it=currentItem();if(!it)return;var srcFile=it.output_pdf||it.source_pdf;if(!srcFile)throw Error('Không có đường dẫn file PDF/PSD nguồn.');reviewFocus({file:srcFile,region:it.region_id});statusLine.text='Đã mở '+srcFile+' và chọn vùng '+it.region_id+'.';});};
            reconcileBtn.onClick=function(){safeGuard(function(){
                var it=currentItem();var proj=(it&&targetProjectFor(it))||opts.project;
                if(!proj)throw Error('Chưa xác định được project để đối soát biên nhận.');
                var recList=pendingReceipts.slice(0);
                var rf=new Folder(receiptDir);
                if(rf.exists){var files=rf.getFiles('*.json'),ri;for(ri=0;ri<files.length;ri++)if(files[ri] instanceof File&&listIndex(recList,files[ri].fsName)<0)recList.push(files[ri].fsName);}
                if(!recList.length){statusLine.text='Không có biên nhận nào cần đối soát.';return;}
                var out=rpc({operation:'feedback_reconcile',project:proj,receipts:recList});
                pendingReceipts=[];
                for(var sp=0;sp<(out.still_pending||[]).length;sp++)pendingReceipts.push(out.still_pending[sp].receipt);
                refreshHeader();
                statusLine.text='Đối soát biên nhận xong: đã khớp='+(out.reconciled||[]).length+', còn pending='+(out.still_pending||[]).length+', lệch='+(out.mismatched||[]).length+'.';
            });};
            rebuildList(null);
            d.show();
            return {localState:localState,pendingReceipts:pendingReceipts};
        }
        function currentLines() { var parsed = translations(); return parsed.pages[MTA.translationKey(parsed,selectedDoc().name,page.selection.index)] || []; }
        page.onChange = function () { state = null; };
        rtl.onClick = function () { state = null; };
        aiDetector.onClick = function () { state = null; syncInputs(); };
        workflowPresetChoice.onChange = function () {
            if (!workflowPresetChoice.selection) return;
            var key = workflowPresetKeys[workflowPresetChoice.selection.index];
            var p = key ? workflowPresets[key] : null;
            if (!p) return;
            var notes = [];
            if (p.detector === 'ai') { if (featureReady('scan_ai')) aiDetector.value = true; else { aiDetector.value = false; notes.push('thiếu scan_ai'); } }
            else if (p.detector === 'opencv') { aiDetector.value = false; }
            var detailMap = {standard: 0, multiscale: 1, koharu: 2, koharu_highres: 3};
            if (detailMap[p.detail] !== undefined) {
                if (p.detail === 'koharu_highres' && !featureReady('koharu_highres')) { detailChoice.selection = 1; notes.push('thiếu HighRes'); }
                else detailChoice.selection = detailMap[p.detail];
            }
            if (p.layout === 'koharu') { koharuOrder.value = featureReady('koharu') || detailChoice.selection.index === 3; magiOrder.value = false; }
            else if (p.layout === 'magi') { magiOrder.value = featureReady('magi'); koharuOrder.value = false; }
            else if (p.layout === 'opencv') { koharuOrder.value = false; magiOrder.value = false; }
            var accelMap = {auto: 0, cpu: 1, coreml: 2, cuda: 3};
            if (accelMap[p.accel] !== undefined) hwChoice.selection = accelMap[p.accel];
            if (p.lang && !lang.selection) { var foundLang = lang.find(p.lang); if (foundLang) lang.selection = foundLang; }
            if (p.engine) {
                for (var ei = 0; ei < engines.length; ei++) {
                    if (engines[ei].id === p.engine) {
                        if (engines[ei].ready) engineChoice.selection = ei;
                        else notes.push('engine ' + p.engine + ' thiếu model');
                        break;
                    }
                }
            }
            state = null; syncInputs();
            status.text = 'Đã áp preset ' + key + (notes.length ? ' (' + notes.join(', ') + ')' : '') + '.';
        };
        detailChoice.onChange = function () {
            state = null;
            if(detailChoice.selection.index===3 && !featureReady('koharu_highres')){
                detailChoice.selection=1;
                if(typeof supervisedPath!=='undefined' && supervisedPath)throw Error('Cần chạy scripts/setup_koharu_highres.py rồi mở lại MMT.');
                alert('Cần chạy scripts/setup_koharu_highres.py rồi mở lại MMT.');
            }
            koharuOrder.enabled=featureReady('koharu') || (detailChoice.selection.index===3 && featureReady('koharu_highres'));
            if(!koharuOrder.enabled)koharuOrder.value=false;
        };
        koharuOrder.onClick = function () { if(koharuOrder.value)magiOrder.value=false; state = null; if(lastEnv)easyRenderPlan(lastEnv); };
        magiOrder.onClick = function () { if(magiOrder.value)koharuOrder.value=false; state = null; if(lastEnv)easyRenderPlan(lastEnv); };
        lang.onChange = function () { state = null; };
        presets.onChange = function () {
            var values = [[10, 32, 1.05], [12, 28, 1.2], [18, 52, 1.05]][presets.selection.index];
            minSize.text = values[0]; maxSize.text = values[1]; leading.text = values[2];
            var preferred = ['ArialMT', 'Arial-ItalicMT', 'Arial-BoldMT'][presets.selection.index];
            for (var f = 0; f < fontIds.length; f++) if (fontIds[f] === preferred) font.selection = f;
        };
        saveFonts.onClick = function () { run(function () {
            MTA.mkdir(fontSettingsFile.parent.fsName);
            MTA.write(fontSettingsFile, MJSON.stringify({dialogue:fontIds[font.selection.index], box:fontIds[boxFont.selection.index], shout:fontIds[shoutFont.selection.index], automatic:autoRoles.value,sizePolicy:options().sizePolicy,standardSize:Number(standardSize.text)}));
            tick('Đã lưu font và cỡ chữ toàn truyện để dùng lần sau.');
        }); };
        sampleFonts.onClick = function () {
            var ids=['Itim-Regular','PatrickHand-Regular','Bangers-Regular'], present=[];
            for(var si=0;si<ids.length;si++){
                var ok=false;for(var sj=0;sj<fontIds.length;sj++)if(fontIds[sj]===ids[si])ok=true;
                if(!ok)present.push(ids[si]);
            }
            if(present.length){alert('Hãy cài các font mẫu và khởi động lại Photoshop: '+present.join(', '));return;}
            chooseFontById(font,ids[0]);chooseFontById(boxFont,ids[1]);chooseFontById(shoutFont,ids[2]);
            uppercaseText.value=true;leading.text='1.08';
            status.text='Đã chọn font comic mẫu; kiểm tra từng vùng trước khi xuất.';
        };
        chooseFolder.onClick = function () {
            var selected = Folder.selectDialog('Chọn thư mục chứa JPG, PNG, PSD');
            if (selected) { inputFolder = selected; sourceInfo.text = selected.fsName + ' (dùng cho cả chương)'; syncEasyFolder(selected); }
        };
        openSources.onClick = function () {
            inputFolder=null;docs=[];docNames=[];state=null;
            for(var di=0;di<app.documents.length;di++){docs.push(app.documents[di]);docNames.push(app.documents[di].name);}
            page.removeAll();for(var dn=0;dn<docNames.length;dn++)page.add('item',docNames[dn]);
            if(!docNames.length)page.add('item','Chưa mở tài liệu');
            page.selection=0;for(var da=0;da<docs.length;da++)if(docs[da]===app.activeDocument)page.selection=da;
            sourceInfo.text=docs.length+' tài liệu đang mở';syncEasyFolder(null);syncInputs();
        };
        setOutput.onClick = function () { var f = Folder.selectDialog('Thư mục lưu file kết quả'); if (f) { outputFolder = f; outInfo.text = f.fsName; restoreLatestQueue(); } };
        check.onClick = function () { run(function () { var r = rpc({operation: 'doctor'}); alert(MJSON.stringify(r)); }); };
        function selectTranslationProject(){
            var picker=new Window('dialog','Project dịch');
            var openProject=picker.add('button',undefined,'Mở project có sẵn…');
            var createProject=picker.add('button',undefined,'Tạo project mới…');
            picker.add('button',undefined,'Hủy',{name:'cancel'});
            openProject.onClick=function(){picker.close(1);};
            createProject.onClick=function(){picker.close(3);};
            var choice=picker.show();if(choice!==1&&choice!==3)return null;
            var projectFile=choice===1?File.openDialog('Mở project dịch (.json)','*.json'):
                File.saveDialog('Chọn tên mới cho project dịch (.json)','*.json');
            if(!projectFile)return;
            if(choice===3&&projectFile.exists)throw Error('Tên project đã tồn tại. Chọn Mở project có sẵn để tiếp tục.');
            if(decodeURI(projectFile.name).toLowerCase()==='key.json')throw Error('Hãy chọn Project JSON.');
            return projectFile;
        }
        var translationSetup = sourceTools.add('button', undefined, 'Dịch AI / project');
        controls.push(translationSetup);
        translationSetup.onClick = function () { run(function () {
            var projectFile=selectTranslationProject();if(!projectFile)return;
            var project=projectFile.fsName, stored=rpc({operation:'translation_load',project:project});
            var prior=stored.profiles.length ? stored.profiles[stored.profiles.length-1].values : {};
            var activePresetKey=(typeof workflowPresetChoice!=='undefined'&&workflowPresetChoice&&workflowPresetChoice.selection&&typeof workflowPresetKeys!=='undefined')?workflowPresetKeys[workflowPresetChoice.selection.index]:'';
            if(activePresetKey && typeof workflowPresets!=='undefined' && workflowPresets[activePresetKey]){
                var wp=workflowPresets[activePresetKey], mergedPrior={}, mk;
                for(mk in prior)if(prior.hasOwnProperty(mk))mergedPrior[mk]=prior[mk];
                var wpKeys=['vision_mode','dialogue_review','group_size','context_segments','max_input_chars','json_mode','temperature'];
                for(var wi=0;wi<wpKeys.length;wi++)if(wp[wpKeys[wi]]!==undefined)mergedPrior[wpKeys[wi]]=wp[wpKeys[wi]];
                if(mergedPrior.series_memory && typeof mergedPrior.series_memory==='object'){
                    var mm={};for(mk in mergedPrior.series_memory)if(mergedPrior.series_memory.hasOwnProperty(mk))mm[mk]=mergedPrior.series_memory[mk];
                    if(wp.story_mode!==undefined)mm.story_mode=wp.story_mode;
                    if(wp.context_qa!==undefined)mm.context_qa=wp.context_qa;
                    mergedPrior.series_memory=mm;
                }
                prior=mergedPrior;
            }
            var dlg=new Window('dialog','Dịch Nhật → Việt — '+projectFile.name);dlg.orientation='column';dlg.alignChildren='fill';
            dlg.add('statictext',undefined,'Cloud gửi OCR và ngữ cảnh tới API. Vision gửi thêm ảnh. Local chỉ dùng endpoint loopback.');
            function field(container,label,value,multi){
                container.add('statictext',undefined,label);
                var e=container.add('edittext',undefined,value || '',multi?{multiline:true,scrolling:true}:{});
                e.preferredSize=multi?[370,44]:[370,22];return e;
            }
            var fields=dlg.add('group');fields.alignChildren=['fill','top'];
            var story=fields.add('group');story.orientation='column';story.alignChildren='fill';
            var glossaryFields=fields.add('group');glossaryFields.orientation='column';glossaryFields.alignChildren='fill';
            var series=field(story,'Tên bộ truyện',prior.series_name,false);
            var general=field(story,'Prompt chung / bối cảnh bộ truyện',prior.general_prompt,true);
            var style=field(story,'Văn phong tiếng Việt',prior.style_prompt || 'Tự nhiên, sát nghĩa.',true);
            var examples=field(story,'Mẫu thoại trước → sau (tối đa 1500 ký tự)',prior.style_examples,true);
            var forbidden=field(glossaryFields,'Từ cấm (phân cách bằng dấu phẩy)',(prior.forbidden_terms||[]).join(', '),false);
            var localization=field(glossaryFields,'Quy tắc Việt hóa',prior.localization_policy,true);
            var glossary=field(glossaryFields,'Glossary / nhân vật',prior.glossary,true);
            var addressPolicy=field(glossaryFields,'Xưng hô theo cặp nhân vật (quan hệ đã xác nhận)',prior.address_policy,true);
            var dialogueReview=dlg.add('checkbox',undefined,'Kiểm tra nghĩa, văn phong và xưng hô sau mỗi nhóm (1 lượt API kiểm tra)');dialogueReview.value=prior.dialogue_review!==false;
            var sceneContext=dlg.add('checkbox',undefined,'Beta · Lọc câu trước theo cảnh, giữ hỏi–đáp và lời nối trang');
            sceneContext.value=prior.scene_context===true;
            var stripJapaneseSuffixes=dlg.add('checkbox',undefined,'Tự bỏ hậu tố Nhật -san/-kun/-chan… trong bản dịch mới');stripJapaneseSuffixes.value=prior.strip_honorifics!==false;
            var preserveCustomNames=dlg.add('checkbox',undefined,'Giữ nguyên tên nhân vật tự đặt trong từ điển (không tự ghi đè theo bộ)');preserveCustomNames.value=prior.preserve_custom_names===true;
            var connectionFields=dlg.add('group');connectionFields.alignChildren='fill';
            var hostField=connectionFields.add('group');hostField.orientation='column';hostField.alignChildren='fill';
            var modelField=connectionFields.add('group');modelField.orientation='column';modelField.alignChildren='fill';
            var url=field(hostField,'API base URL',prior.base_url || 'https://api.vilao.ai/v1',false);
            var model=field(modelField,'Model ID',prior.model || '',false);
            var reviewFields=dlg.add('group');reviewFields.alignChildren='fill';
            var reviewModelField=reviewFields.add('group');reviewModelField.orientation='column';reviewModelField.alignChildren='fill';
            var reviewModel=field(reviewModelField,'Model biên tập (tuỳ chọn; trống = dùng chung Model ID)',prior.review_model || '',false);
            var reviewThinkCol=reviewFields.add('group');reviewThinkCol.orientation='column';reviewThinkCol.alignChildren='left';
            reviewThinkCol.add('statictext',undefined,'Thinking biên tập:');
            var reviewThinkingModes=['','default','disabled','enabled','adaptive','adaptive_max'];
            var reviewThinking=reviewThinkCol.add('dropdownlist',undefined,['(theo model dịch)','default','disabled','enabled','adaptive','adaptive_max']);
            reviewThinking.selection=0;
            for(var rti=1;rti<reviewThinkingModes.length;rti++)if(reviewThinkingModes[rti]===prior.review_thinking)reviewThinking.selection=rti;
            var opts=dlg.add('group');opts.add('statictext',undefined,'Biến API key:');
            var keyEnv=opts.add('edittext',undefined,prior.key_env || 'MANGA_TRANSLATION_API_KEY');keyEnv.characters=25;
            opts.add('statictext',undefined,'Tokens:');var tokens=opts.add('edittext',undefined,String(prior.max_tokens || 4096));tokens.characters=6;
            opts.add('statictext',undefined,'Nhóm:');var groupSize=opts.add('edittext',undefined,String(prior.group_size || 20));groupSize.characters=4;
            opts.add('statictext',undefined,'Ký tự đầu vào:');var inputLimit=opts.add('edittext',undefined,String(prior.max_input_chars || 24000));inputLimit.characters=6;
            opts.add('statictext',undefined,'Câu trước:');var contextLimit=opts.add('edittext',undefined,String(prior.context_segments===undefined?6:prior.context_segments));contextLimit.characters=3;
            var pricing=dlg.add('group');pricing.add('statictext',undefined,'Timeout (giây):');var timeout=pricing.add('edittext',undefined,String(prior.timeout || 90));timeout.characters=4;
            pricing.add('statictext',undefined,'Retry:');var retries=pricing.add('edittext',undefined,String(prior.retries===undefined?1:prior.retries));retries.characters=3;
            pricing.add('statictext',undefined,'Giá / triệu token vào:');var priceIn=pricing.add('edittext',undefined,prior.input_price_per_million===null || prior.input_price_per_million===undefined?'':String(prior.input_price_per_million));priceIn.characters=6;
            pricing.add('statictext',undefined,'ra:');var priceOut=pricing.add('edittext',undefined,prior.output_price_per_million===null || prior.output_price_per_million===undefined?'':String(prior.output_price_per_million));priceOut.characters=6;
            var capabilities=dlg.add('group');var jsonMode=capabilities.add('checkbox',undefined,'API hỗ trợ JSON mode');jsonMode.value=!!prior.json_mode;
            var thinkingModes=['default','disabled','enabled','adaptive','adaptive_max'];
            capabilities.add('statictext',undefined,'Thinking:');var thinking=capabilities.add('dropdownlist',undefined,thinkingModes);
            thinking.selection=0;
            for(var ti=0;ti<thinkingModes.length;ti++)if(thinkingModes[ti]===prior.thinking)thinking.selection=ti;
            capabilities.add('statictext',undefined,'Ảnh:');var vision=capabilities.add('dropdownlist',undefined,['off','target_crop','page']);
            vision.selection=prior.vision_mode==='target_crop'?1:(prior.vision_mode==='page'?2:0);
            vision.helpTip='Chỉ bật nếu provider hỗ trợ ảnh. Crop có thể chứa nội dung lân cận; page gửi cả trang và có thể lộ diễn biến.';
            var autoAccept=dlg.add('checkbox',undefined,'Tự chấp nhận câu không có flag sau QA kỹ thuật (không kiểm chứng nghĩa)');autoAccept.value=!!prior.auto_accept;
            var providerRow=dlg.add('group');
            providerRow.add('statictext',undefined,'Provider');
            var providerChoice=providerRow.add('dropdownlist',undefined,['Cloud','Local','Hybrid']);
            providerChoice.selection=prior.provider_kind==='local_openai_compatible'?1:(prior.provider_kind==='hybrid_openai_compatible'?2:0);
            var currentProvider=providerChoice.selection.index;
            var localUrl=providerRow.add('edittext',undefined,prior.local_base_url || 'http://127.0.0.1:8080/v1');
            localUrl.characters=27;
            var localModel=providerRow.add('edittext',undefined,prior.local_model || '');
            localModel.characters=18;
            var probe=providerRow.add('button',undefined,'Kiểm tra model local');
            var providerOptions=dlg.add('group');
            var consent=providerOptions.add('checkbox',undefined,'Hybrid: cho phép Cloud khi model local không khả dụng');
            consent.value=prior.allow_cloud_fallback===true;
            var localStream=providerOptions.add('checkbox',undefined,'Local: nhận SSE');localStream.value=prior.local_stream===true;
            var cloudUrl=currentProvider===1?'https://api.vilao.ai/v1':url.text;
            var cloudModel=currentProvider===1?'':model.text;
            var soloUrl=currentProvider===1?url.text:'http://127.0.0.1:8080/v1';
            var soloModel=currentProvider===1?model.text:'';
            function syncProvider(){
                var mode=providerChoice.selection.index;
                localUrl.enabled=localModel.enabled=consent.enabled=mode===2;probe.enabled=mode!==0;
                localStream.enabled=mode!==0;
                vision.enabled=mode===0;
                if(mode!==0)vision.selection=0;
            }
            providerChoice.onChange=function(){
                var next=providerChoice.selection.index;
                if(currentProvider===1){soloUrl=url.text;soloModel=model.text;}
                else{cloudUrl=url.text;cloudModel=model.text;}
                url.text=next===1?soloUrl:cloudUrl;model.text=next===1?soloModel:cloudModel;
                currentProvider=next;syncProvider();
            };
            probe.onClick=function(){try{
                var hybrid=providerChoice.selection.index===2;
                var r=rpc({operation:'translation_local_models',project:project,
                    base_url:hybrid?localUrl.text:url.text,model:hybrid?localModel.text:model.text});
                var labels=[];
                for(var i=0;i<r.models.length;i++)labels.push(r.models[i].id+(r.models[i].context_length?' · '+r.models[i].context_length+' token':''));
                note.text=r.status+' · '+labels.join(', ');
            }catch(e){note.text=String(e.message||e);}};
            syncProvider();
            var memoryConfig=prior.series_memory || false;
            var memoryBar=dlg.add('group');
            var memoryButton=memoryBar.add('button',undefined,'Series Memory…');
            var memoryStatus=memoryBar.add('statictext',undefined,memoryConfig?'Bật · '+(memoryConfig.series_root?memoryConfig.series_root+'/':'')+memoryConfig.database:'Tắt');
            var referenceButton=memoryBar.add('button',undefined,'Đối chiếu bản tham chiếu…');
            referenceButton.onClick=function(){
                var page=app.documents.length?decodeURI(app.activeDocument.name):'';
                MTAReference.open(project,series.text,page,rpc);
            };
            memoryButton.onClick=function(){
                var selected=MTAMemory.open(project,memoryConfig,rpc,series.text);
                if(selected===undefined)return;
                memoryConfig=selected;
                memoryStatus.text=selected?'Bật · '+(selected.series_root?selected.series_root+'/':'')+selected.database:'Tắt';
                note.text='Bấm Lưu profile hoặc Tạo lượt mới để áp dụng.';
            };
            var action=dlg.add('group');action.orientation='column';action.alignChildren='left';
            var setupActions=action.add('group'), reviewActions=action.add('group');
            var saveProfile=setupActions.add('button',undefined,'Lưu profile');var previewPrompt=setupActions.add('button',undefined,'Xem prompt');var previewGroup=setupActions.add('button',undefined,'Xem context nhóm');var sampleProfile=setupActions.add('button',undefined,'Mẫu Mayonaka');
            var indexPages=setupActions.add('button',undefined,'Scan / index trang');var newRun=setupActions.add('button',undefined,'Tạo lượt mới');
            var runTranslation=reviewActions.add('button',undefined,'Dịch / tiếp tục');var retryFailed=reviewActions.add('button',undefined,'Thử lại nhóm lỗi');
            var hasFailedRun=false;if(stored.runs.length){var lr=stored.runs[stored.runs.length-1].groups||[];for(var rfi=0;rfi<lr.length;rfi++)if(lr[rfi].status==='failed'){hasFailedRun=true;break;}}
            retryFailed.enabled=hasFailedRun;var editOcr=reviewActions.add('button',undefined,'Sửa OCR');var reviewTranslation=reviewActions.add('button',undefined,'Duyệt câu');var importFeedback=reviewActions.add('button',undefined,'Nhập sửa tay…');var applyPage=reviewActions.add('button',undefined,'Dùng trang đang mở');
            var draftReview=dlg.add('button',undefined,'Xem bản dịch nháp trang đang mở (chưa duyệt)');
            var oneClick=dlg.add('button',undefined,'Chạy volume: scan → OCR → dịch → PSD nháp');
            oneClick.helpTip='Xử lý các trang đã mở hoặc thư mục ảnh; tự lưu checkpoint, không tự xác nhận OCR hay bản dịch. Chữ chưa clean được giữ dạng layer ẩn; chữ không vừa có layer dự phòng và cảnh báo.';
            var stopVolume=dlg.add('button',undefined,'Dừng tại điểm an toàn');stopVolume.enabled=false;
            reviewActions.add('button',undefined,'Đóng',{name:'cancel'});
            var note=dlg.add('statictext',undefined,'',{multiline:true});note.preferredSize=[700,44];
            function profile(){
                var value={series_name:series.text,general_prompt:general.text,style_prompt:style.text,localization_policy:localization.text,glossary:glossary.text,address_policy:addressPolicy.text,dialogue_review:dialogueReview.value,base_url:url.text,model:model.text,key_env:keyEnv.text,max_tokens:Number(tokens.text),group_size:Number(groupSize.text),max_input_chars:Number(inputLimit.text),context_segments:Number(contextLimit.text),timeout:Number(timeout.text),retries:Number(retries.text),input_price_per_million:priceIn.text?Number(priceIn.text):null,output_price_per_million:priceOut.text?Number(priceOut.text):null,json_mode:jsonMode.value,thinking:thinking.selection.text,vision_mode:vision.selection.text,auto_accept:autoAccept.value,strip_honorifics:stripJapaneseSuffixes.value===true};
                var rm=String(reviewModel.text||'').replace(/^\s+|\s+$/g,'');
                if(rm)value.review_model=rm;
                var rt=reviewThinking.selection?reviewThinkingModes[reviewThinking.selection.index]:'';
                if(rt)value.review_thinking=rt;
                if(preserveCustomNames.value===true)value.preserve_custom_names=true;
                var terms=MTADialogue.parseTerms(forbidden.text);
                if(terms.length||prior.forbidden_terms!==undefined)value.forbidden_terms=terms;
                if(examples.text||prior.style_examples!==undefined)value.style_examples=examples.text;
                if(memoryConfig)value.series_memory=memoryConfig;
                if(sceneContext.value)value.scene_context=true;
                var providerMode=providerChoice.selection.index;
                if(providerMode===1 || providerMode===2){
                    value.provider_kind=providerMode===1?'local_openai_compatible':'hybrid_openai_compatible';
                    value.vision_mode='off';
                    value.local_stream=localStream.value===true;
                }
                if(providerMode===2){
                    value.local_base_url=localUrl.text;value.local_model=localModel.text;
                    value.allow_cloud_fallback=consent.value===true;
                }
                return value;
            }
            function loadProject(){return rpc({operation:'translation_load',project:project});}
            function latestRun(data){if(!data.runs.length)throw Error('Chưa có lượt dịch');return data.runs[data.runs.length-1];}
            var volumeRunning=false;
            stopVolume.onClick=function(){cancelled=true;note.text='Đang dừng tại điểm an toàn…';};
            dlg.onClose=function(){if(volumeRunning){cancelled=true;return false;}return true;};
            oneClick.onClick=function(){if(volumeRunning)return;volumeRunning=true;cancelled=false;activeTaskDialog=dlg;oneClick.enabled=false;draftReview.enabled=false;action.enabled=false;stopVolume.enabled=true;try{
                var result=runVolume({project:project,profile:profile(),title:'Báo cáo: '+(series.text||'bộ truyện'),note:function(t){note.text=t;}});
                if(result.aborted)throw Error(volumeAbortMessage(result.abortReason));
            }catch(e){alert(e.message);}finally{volumeRunning=false;activeTaskDialog=null;oneClick.enabled=true;draftReview.enabled=true;action.enabled=true;stopVolume.enabled=false;cancelled=false;dlg.update();}};
            saveProfile.onClick=function(){try{rpc((function(q){var pk=(typeof workflowPresetChoice!=='undefined'&&workflowPresetChoice&&workflowPresetChoice.selection&&typeof workflowPresetKeys!=='undefined')?workflowPresetKeys[workflowPresetChoice.selection.index]:'';if(pk)q.preset=pk;return q;})({operation:'translation_profile',project:project,profile:profile()}));note.text='Đã lưu profile theo revision.';}catch(e){alert(e.message);}};
            sampleProfile.onClick=function(){try{var p=rpc({operation:'translation_preset',name:'mayonaka_sample'});series.text=p.series_name;general.text=p.general_prompt;style.text=p.style_prompt;examples.text=p.style_examples||'';localization.text=p.localization_policy;glossary.text=p.glossary;forbidden.text=(p.forbidden_terms||[]).join(', ');addressPolicy.text=p.address_policy||'';dialogueReview.value=p.dialogue_review!==false;note.text='Đã điền mẫu từ trang 04–07; kiểm tra rồi bấm Lưu profile. Không tự tạo canon.';}catch(e){alert(e.message);}};
            previewPrompt.onClick=function(){try{
                var p=rpc({operation:'translation_preview_prompt',project:project,profile:profile()});
                var d=new Window('dialog','Prompt đã ghép');var t=d.add('edittext',undefined,p.prompt,{multiline:true,scrolling:true,readonly:true});t.preferredSize=[700,500];d.add('button',undefined,'Đóng',{name:'ok'});d.show();
            }catch(e){alert(e.message);}};
            previewGroup.onClick=function(){try{
                var run=latestRun(loadProject()),selected=-1;
                if(!run.groups.length)throw Error('Lượt này không có nhóm.');
                var d=new Window('dialog','Context Inspector');
                var groups=d.add('dropdownlist',undefined,[]);
                for(var n=0;n<run.groups.length;n++){
                    var group=run.groups[n];
                    groups.add('item','Nhóm '+(n+1)+' · '+group.status+' · '+(group.targets.length?group.targets[0].page_id:''));
                    if(selected<0&&group.status!=='completed')selected=n;
                }
                var t=d.add('edittext',undefined,'',{multiline:true,scrolling:true,readonly:true});t.preferredSize=[700,500];
                function formatSceneContext(scene){
                    var lines=['Ngữ cảnh theo cảnh · giữ '+scene.kept+'/'+scene.available+' câu · '+scene.aligned+' bản dịch trước'];
                    var reasons={quote:'Trích dẫn',question:'Câu hỏi',reply:'Lời đáp',continuation:'Câu nối',
                        adjacent:'Liền trước',approved:'Bản đã duyệt',same_panel:'Cùng khung',recent:'Gần nhất',scene_break:'Chuyển cảnh',older:'Xa lượt thoại'};
                    for(var i=0;i<scene.turns.length;i++){
                        var row=scene.turns[i];
                        lines.push('  '+(row.kept?'Giữ ':'Bỏ ')+(row.page||'')+' · '+(row.region||row.id)+' · '+
                            (row.budget_cut?'Vượt giới hạn':reasons[row.reason]||row.reason)+(row.aligned?' · Nhật + Việt':''));
                    }
                    return lines.join('\n');
                }
                function formatApiContext(audit,group){
                    var targets={},lines=['Dữ kiện trong yêu cầu API',audit.at||'',audit.model||''];
                    for(var i=0;i<group.targets.length;i++){
                        var target=group.targets[i];
                        targets['$'+target.id]=target.page_id+'/'+target.region_id;
                    }
                    function omissions(items){
                        var reason={context_trimmed:'Rút gọn ngữ cảnh',memory_budget:'Vượt ngân sách Memory',
                            fact_limit:'Vượt số dữ kiện',review_budget:'Vượt ngân sách Review',story_budget:'Vượt ngân sách Story RAG',
                            memory_unavailable:'Không đọc được Memory',quotation:'Lời trích dẫn',
                            role_unverified_or_out_of_scope:'Cần duyệt lại vai hoặc kiểm tra bộ truyện',conflict:'Dữ kiện mâu thuẫn'};
                        for(var j=0;items&&j<items.length;j++){
                            var item=items[j],ids=[];
                            for(var n=0;n<item.target_ids.length;n++)ids.push(targets['$'+item.target_ids[n]]||item.target_ids[n]);
                            lines.push('  '+ids.join(', ')+' · '+(reason[item.reason]||item.reason)+' · '+item.item);
                        }
                    }
                    function append(label,record){
                        lines.push('',label+' · '+record.status);
                        if(record.scene_context)lines.push(formatSceneContext(record.scene_context));
                        var wire=record.wire_context;
                        if(wire&&wire.input_chars)lines.push('Đầu vào văn bản · '+wire.input_chars+' ký tự');
                        if(wire)lines.push('HTTP '+wire.http_status+' · '+wire.targets+' bóng · Memory '+wire.series_memory+
                            ' · Story RAG '+wire.story_rag+' · Có cả hai '+wire.both,
                            'SHA-256 nội dung HTTP '+wire.body_sha256);
                        if(record.roles)for(var id in record.roles)if(record.roles.hasOwnProperty(id)){
                            var role=record.roles[id];
                            lines.push('  '+(targets['$'+id]||id)+' · '+(role.speaker||'?')+' → '+(role.addressee||'?'));
                        }
                        for(var c=0;record.meaning_checks&&c<record.meaning_checks.length;c++){
                            var check=record.meaning_checks[c];
                            lines.push('  Kiểm nghĩa '+(targets['$'+check.id]||check.id)+' · '+check.check);
                        }
                        omissions(record.omitted);
                        if(record.review_focus&&record.review_focus.length)
                            lines.push('Chỉ dẫn bổ sung cho Review',record.review_focus.join('\n'));
                        var sections=['series_memory','story_rag'];
                        for(var j=0;j<sections.length;j++){
                            var key=sections[j],facts=record.facts[key]||[];
                            lines.push(key==='story_rag'?'Story RAG ('+facts.length+')':'Series Memory ('+facts.length+')');
                            for(var f=0;f<facts.length;f++){
                                var fact=facts[f],where=[];
                                for(var n=0;n<fact.target_ids.length;n++)where.push(targets['$'+fact.target_ids[n]]||fact.target_ids[n]);
                                lines.push('  '+where.join(', ')+' · '+fact.kind+' · '+fact.subject+
                                    (fact.object?' → '+fact.object:'')+' · '+fact.value+' ['+fact.id+']');
                            }
                            var omitted=record.omitted_from_draft&&record.omitted_from_draft[key];
                            if(omitted&&omitted.length)lines.push('  Đã bỏ khi thu gọn Review: '+omitted.join(', '));
                        }
                        if(record.story_omitted_by_budget&&record.story_omitted_by_budget.length)
                            lines.push('Story RAG vượt giới hạn Draft: '+record.story_omitted_by_budget.join(', '));
                    }
                    if(audit.draft)append('Draft',audit.draft);
                    for(var ri=0;group.results&&ri<group.results.length;ri++){
                        var resultRow=group.results[ri],changes=resultRow.text_adjustments;
                        for(var ci=0;changes&&ci<changes.length;ci++){
                            var edit=changes[ci];
                            if(edit.kind==='context_repair')lines.push('', 'QA v7.2 · '+(targets['$'+resultRow.id]||resultRow.id)+
                                ' · '+edit.reason, 'Review · '+edit.from, 'Đề xuất · '+edit.to,
                                'Memory · '+edit.memory_ids.join(', '), 'Story RAG · '+edit.story_ids.join(', '));
                        }
                    }
                    if(audit.review_status)lines.push('', 'Trạng thái Review · '+audit.review_status);
                    omissions(audit.review_omitted);
                    for(var r=0;r<audit.review_requests.length;r++)append('Review '+(r+1),audit.review_requests[r]);
                    for(var k=0;audit.local_name_checks&&k<audit.local_name_checks.length;k++){
                        var nameCheck=audit.local_name_checks[k];
                        lines.push('Kiểm tên cục bộ (không gửi API) · '+targets['$'+nameCheck.target_ids[0]]+
                            ' · '+nameCheck.object+' → '+nameCheck.value);
                    }
                    return lines.join('\n');
                }
                function showContext(semantic){try{
                    var inspected=run.groups[groups.selection.index];
                    var p=rpc({operation:'translation_preview_group',project:project,run_id:run.id,group_id:inspected.id,semantic_terms:semantic===true});
                    t.text=p.api_context?formatApiContext(p.api_context,inspected):'Chưa có bản ghi ngữ cảnh API cho nhóm này.';
                    if(p.scene_context)t.text+='\n\nDự kiến · '+formatSceneContext(p.scene_context);
                    if(p.memory&&p.memory.name_conflicts&&p.memory.name_conflicts.length)
                        t.text+='\n\nĐã bỏ qua dữ kiện xung đột tên Ajisawa. Kiểm tra trong Series Memory · '+p.memory.name_conflicts.join(', ');
                    if(p.story_rag&&p.story_rag.ranking){
                        var ranking=p.story_rag.ranking;
                        t.text+='\n\nStory RAG · '+p.story_rag.selected+'/'+ranking.candidates+' dữ kiện · '+ranking.targets+' bóng';
                        if(p.story_rag.status==='exact_fallback')
                            t.text+='\nE5 không khả dụng hoặc trả điểm lỗi. Nhóm này chỉ dùng Exact.';
                        else if(ranking.semantic_batches)
                            t.text+='\nE5 đã xét '+ranking.semantic_pairs+' cặp bóng và dữ kiện trong '+ranking.semantic_batches+' lượt ngoại tuyến.';
                    }
                    if(p.memory&&p.memory.coverage){
                        var counts=p.memory.coverage;
                        t.text+='\n\nDự kiến có cả Memory và Story RAG trên '+counts.both+'/'+counts.targets+' bóng.';
                        if(p.memory.blocked)t.text+='\nNhóm này sẽ dừng trước khi gọi API. Kiểm tra nguồn, vai và dữ kiện đã duyệt.';
                    }
                    if(p.preview_unavailable){t.text+='\n\n'+p.preview_unavailable;return;}
                    t.text+='\n\nXem trước Draft theo dữ liệu hiện tại\nSYSTEM:\n'+p.system+'\n\nUSER JSON:\n'+MJSON.stringify(p.payload)+'\n\nKý tự: '+p.input_chars+'/'+p.max_input_chars+'; context cũ bị giới hạn: '+p.omitted_context_count+'\nMemory và bằng chứng: '+MJSON.stringify(p.memory);
                    if(p.story_rag)t.text+='\n\nStory RAG xem trước và bằng chứng:\n'+MJSON.stringify(p.story_rag);
                    if(p.semantic_terms)t.text+='\n\nGợi ý thuật ngữ E5 cho câu đầu, chỉ để duyệt:\n'+MJSON.stringify(p.semantic_terms);
                }catch(error){if(semantic)t.text+='\n\nE5: '+String(error.message||error);else t.text=String(error.message||error);}}
                groups.onChange=function(){showContext(false);};
                groups.selection=Math.max(0,selected);groups.onChange();
                var inspectorActions=d.add('group');
                inspectorActions.add('button',undefined,'Gợi ý thuật ngữ E5').onClick=function(){showContext(true);};
                inspectorActions.add('button',undefined,'Đóng',{name:'ok'});d.show();
            }catch(e){alert(e.message);}};
            indexPages.onClick=function(){try{
                var sources=inputFolder?inputFolder.getFiles(function(f){return f instanceof File && MTA.sourceNameAllowed(f.name);}):docs.slice(0);
                if(!sources.length)throw Error('Không có trang');
                if(inputFolder)sources.sort(function(a,b){var aa=decodeURI(a.name).match(/\d+|\D+/g),bb=decodeURI(b.name).match(/\d+|\D+/g);for(var z=0;z<Math.min(aa.length,bb.length);z++){var av=/^\d+$/.test(aa[z])?Number(aa[z]):aa[z].toLowerCase(),bv=/^\d+$/.test(bb[z])?Number(bb[z]):bb[z].toLowerCase();if(av<bv)return -1;if(av>bv)return 1;}return aa.length-bb.length;});
                for(var ix=0;ix<sources.length;ix++){
                    if(cancelled)throw Error('Đã hủy');var doc=null,own=false;
                    try{if(inputFolder){doc=app.open(sources[ix]);own=true;}else doc=sources[ix];
                        note.text='Đang scan '+(ix+1)+'/'+sources.length;dlg.update();
                        var scanned=detect(doc);rpc({operation:'translation_index',project:project,manifest:scanned.manifestPath,page_id:decodeURI(doc.name),ordinal:ix+1});
                    }finally{if(own&&doc)doc.close(SaveOptions.DONOTSAVECHANGES);}
                }
                note.text='Đã index '+sources.length+' trang. Kiểm tra OCR trước khi dịch.';
            }catch(e){alert(e.message);}};
            newRun.onClick=function(){try{rpc((function(q){var pk=(typeof workflowPresetChoice!=='undefined'&&workflowPresetChoice&&workflowPresetChoice.selection&&typeof workflowPresetKeys!=='undefined')?workflowPresetKeys[workflowPresetChoice.selection.index]:'';if(pk)q.preset=pk;return q;})({operation:'translation_profile',project:project,profile:profile()}));var r=rpc({operation:'translation_prepare',project:project}).data;note.text='Đã tạo lượt mới: '+r.groups.length+' nhóm, '+r.blocked_ids.length+' vùng thiếu nguồn.';}catch(e){alert(e.message);}};
            function executeAutopilot(retryParked){try{
                rpc((function(q){var pk=(typeof workflowPresetChoice!=='undefined'&&workflowPresetChoice&&workflowPresetChoice.selection&&typeof workflowPresetKeys!=='undefined')?workflowPresetKeys[workflowPresetChoice.selection.index]:'';if(pk)q.preset=pk;return q;})({operation:'translation_profile',project:project,profile:profile()}));
                var data=loadProject(), run=data.runs.length?data.runs[data.runs.length-1]:null;
                var incomplete=false;if(run)for(var k=0;k<run.groups.length;k++)if(run.groups[k].status!=='completed')incomplete=true;
                var rep=null,runId=(run&&incomplete)?run.id:null,first=true;
                do{
                    var req={operation:'translation_autopilot',project:project,budget_seconds:140};
                    if(runId)req.run_id=runId;
                    if(retryParked && first)req.retry_parked=true;
                    first=false;
                    rep=rpc(req);runId=rep.run_id;
                    note.text='Đang dịch: '+rep.completed+'/'+rep.total+' nhóm'+(rep.parked.length?' — '+rep.parked.length+' nhóm lỗi':'');dlg.update();
                }while(!rep.done && !rep.aborted);
                var finalRun=loadProject();finalRun=finalRun.runs[finalRun.runs.length-1];
                var parkedCount=rep.parked?rep.parked.length:0;
                retryFailed.enabled=parkedCount>0;
                var parkedIds=[];
                for(var pi=0;pi<parkedCount && pi<5;pi++)parkedIds.push(rep.parked[pi].group_id);
                var head=rep.aborted?('Dừng: '+rep.abort_reason+'. ')
                    :(parkedCount?('Chạy hết hàng đợi — CHƯA ĐỦ ('+rep.completed+'/'+rep.total+' nhóm). Nhóm lỗi: '+parkedIds.join(', ')+(parkedCount>5?'…':'')+'. Bấm "Thử lại nhóm lỗi". ')
                    :('Dịch đủ '+rep.completed+'/'+rep.total+' nhóm. '));
                note.text=head+(rep.auto_excluded&&rep.auto_excluded.count?'Đã tự loại '+rep.auto_excluded.count+' vùng không phải hội thoại. ':'')+finalRun.blocked_ids.length+' vùng chưa đọc được; duyệt trước khi dùng.';
            }catch(e){alert(e.message);}}
            runTranslation.onClick=function(){executeAutopilot(false);};
            retryFailed.onClick=function(){executeAutopilot(true);};
            editOcr.onClick=function(){try{
                var data=loadProject(),items=[];for(var p=0;p<data.pages.length;p++)for(var s=0;s<data.pages[p].segments.length;s++)items.push(data.pages[p].segments[s]);
                if(!items.length)throw Error('Chưa index trang');var d=new Window('dialog','Kiểm tra và sửa OCR');d.orientation='column';d.alignChildren='fill';
                var list=d.add('listbox',undefined,[]);list.preferredSize=[700,220];for(var i=0;i<items.length;i++)list.add('item',items[i].page_id+' / '+items[i].region_id+' | '+(items[i].jp || '[chưa đọc được]'));
                var firstCrop=rpc({operation:'translation_ocr_crop',project:project,segment_id:items[0].id}).data;
                var picture=d.add('image',undefined,new File(firstCrop.crop));picture.maximumSize=[400,300];
                var original=d.add('statictext',undefined,'',{multiline:true});original.preferredSize=[700,60];
                var edit=d.add('edittext',undefined,'',{multiline:true,scrolling:true});edit.preferredSize=[700,80];
                d.add('statictext',undefined,'Furigana (mỗi dòng: chữ gốc=âm đọc; không tự nhận diện)');
                var ruby=d.add('edittext',undefined,'',{multiline:true,scrolling:true});ruby.preferredSize=[700,45];
                var candidate=d.add('edittext',undefined,'',{multiline:true,scrolling:true,readonly:true});candidate.preferredSize=[700,60];
                var suggestions={},basedOn='manual';
                var buttons=d.add('group'),suggest=buttons.add('button',undefined,'Baberu gợi ý'),suggestPage=buttons.add('button',undefined,'Baberu cả trang'),useSuggestion=buttons.add('button',undefined,'Dùng gợi ý'),useVisual=buttons.add('button',undefined,'Dùng Visual OCR'),save=buttons.add('button',undefined,'Lưu nguồn đã sửa'),verify=buttons.add('button',undefined,'Xác nhận đã kiểm tra'),exclude=buttons.add('button',undefined,'Bỏ qua / dùng lại vùng');buttons.add('button',undefined,'Đóng',{name:'cancel'});
                var rubyActions=d.add('group'),saveRuby=rubyActions.add('button',undefined,'Lưu furigana gợi ý'),verifyRuby=rubyActions.add('button',undefined,'Xác nhận furigana');
                list.onChange=function(){if(!list.selection)return;try{
                    var item=items[list.selection.index];
                    var info=rpc({operation:'translation_ocr_crop',project:project,segment_id:item.id}).data;
                    picture.image=ScriptUI.newImage(new File(info.crop));
                    original.text='OCR gốc: '+(item.raw_ocr || '')+'\nTrạng thái: '+(item.source_status || 'unreviewed');
                    if(info.baberu_stats && typeof info.baberu_stats.max_cost==='number'){
                        original.text+=' · Baberu max_cost: '+info.baberu_stats.max_cost.toFixed(2);
                    }
                    if(info.visual_ocr && info.visual_ocr.main_text!==undefined){
                        original.text+='\nVisual OCR'+(info.visual_ocr.uncertain?' (nghi ngờ)':'')+': '+info.visual_ocr.main_text;
                    }
                    if(info.ocr_review && info.ocr_review.reason==='highres_proposal'){
                        original.text+='\nHighRes tìm thêm vùng chữ, cần duyệt trước khi dịch. Baberu đọc '+info.ocr_review.candidate;
                    }
                    if(info.ocr_review && info.ocr_review.reason==='no_text_evidence'){
                        original.text+='\nCần xem lại ảnh — thiếu bằng chứng có chữ. Baberu đọc: '+info.ocr_review.candidate;
                    }
                    edit.text=item.jp || '';
                    basedOn=(item.source_provenance && item.source_provenance.based_on)||'manual';
                    candidate.text=suggestions[item.id]||'';
                    var lines=[];for(var ri=0;ri<(item.ruby||[]).length;ri++)lines.push(item.ruby[ri].base+'='+item.ruby[ri].reading);
                    ruby.text=lines.join('\n');d.layout.layout(true);
                }catch(e){alert(e.message);}};
                function storeRuby(confirmed){if(!list.selection)return;var item=items[list.selection.index],lines=ruby.text.split(/\r?\n/),entries=[];for(var ri=0;ri<lines.length;ri++){if(!lines[ri].replace(/\s/g,''))continue;var eq=lines[ri].indexOf('=');if(eq<1)throw Error('Mỗi dòng furigana phải có dạng chữ gốc=âm đọc');entries.push({base:lines[ri].slice(0,eq).replace(/^\s+|\s+$/g,''),reading:lines[ri].slice(eq+1).replace(/^\s+|\s+$/g,'')});}var result=rpc({operation:'translation_ruby',project:project,segment_id:item.id,entries:entries,confirmed:confirmed}).data;item.ruby=result.ruby;note.text='Đã lưu furigana; tạo lượt dịch mới nếu cần.';}
                saveRuby.onClick=function(){try{storeRuby(false);}catch(e){alert(e.message);}};verifyRuby.onClick=function(){try{storeRuby(true);}catch(e){alert(e.message);}};
                save.onClick=function(){try{if(!list.selection)return;var item=items[list.selection.index];rpc({operation:'translation_source',project:project,segment_id:item.id,text:edit.text,based_on:basedOn});item.jp=edit.text;item.source_status='user_corrected';item.source_provenance={based_on:basedOn};list.selection.text=item.page_id+' / '+item.region_id+' | '+edit.text;note.text='Nguồn đã đổi; tạo lượt dịch mới nếu cần.';}catch(e){alert(e.message);}};
                verify.onClick=function(){try{if(!list.selection)return;var item=items[list.selection.index];rpc({operation:'translation_source',project:project,segment_id:item.id,text:edit.text,verified:true,based_on:basedOn});item.jp=edit.text;item.source_status='verified';item.source_provenance={based_on:basedOn};list.selection.text=item.page_id+' / '+item.region_id+' [đã kiểm tra] | '+edit.text;note.text='Đã xác nhận OCR; tạo lượt dịch mới.';}catch(e){alert(e.message);}};
                exclude.onClick=function(){try{if(!list.selection)return;var item=items[list.selection.index],excluded=item.source_status!=='excluded';var changed=rpc({operation:'translation_exclude',project:project,segment_id:item.id,excluded:excluded}).data;items[list.selection.index]=changed;list.selection.text=item.page_id+' / '+item.region_id+(excluded?' [bỏ qua]':' [dùng lại]')+' | '+(item.jp || '');note.text='Đã thay đổi vùng cần dịch; tạo lượt mới.';}catch(e){alert(e.message);}};
                suggest.onClick=function(){try{if(!list.selection)return;candidate.text='Đang đọc Baberu…';d.update();var item=items[list.selection.index],info=rpc({operation:'translation_ocr_crop',project:project,segment_id:item.id,candidate:true}).data;suggestions[item.id]=info.candidate || '';candidate.text=suggestions[item.id]; }catch(e){candidate.text='';alert(e.message);}};
                suggestPage.onClick=function(){try{if(!list.selection)return;var pageId=items[list.selection.index].page_id,ids=[];for(var bi=0;bi<items.length;bi++)if(items[bi].page_id===pageId && items[bi].source_status!=='excluded')ids.push(items[bi].id);
                    for(var bo=0;bo<ids.length;bo+=8){if(cancelled)throw Error('Đã hủy');candidate.text='Đang đọc '+Math.min(bo+8,ids.length)+'/'+ids.length+' vùng…';d.update();var batch=rpc({operation:'translation_ocr_suggest_batch',project:project,segment_ids:ids.slice(bo,bo+8)}).data.items;for(var bj=0;bj<batch.length;bj++)suggestions[batch[bj].segment_id]=batch[bj].candidate || '';}
                    candidate.text=suggestions[items[list.selection.index].id]||'';note.text='Đã tạo gợi ý OCR, chưa thay nguồn hay xác nhận.';
                }catch(e){candidate.text='';alert(e.message);}};
                edit.onChanging=function(){basedOn='manual';};
                useSuggestion.onClick=function(){if(candidate.text){edit.text=candidate.text;basedOn='baberu';}};
                useVisual.onClick=function(){if(!list.selection)return;var item=items[list.selection.index];if(item.visual_ocr && item.visual_ocr.main_text){edit.text=item.visual_ocr.main_text;basedOn='visual_ocr';}};
                list.selection=0;list.onChange();d.show();
            }catch(e){alert(e.message);}};
            reviewTranslation.onClick=function(){try{openTranslationReview(project);}catch(e){alert(e.message);}};
            importFeedback.onClick=function(){try{openFeedbackImporter({project:project,sidecarFolder:outputFolder});}catch(e){alert(e.message);}};
            draftReview.onClick=function(){try{
                var run=latestRun(loadProject()),doc=selectedDoc(),pages=rpc({operation:'translation_draft_mapping',project:project,run_id:run.id}).data.pages,found=null;
                for(var q=0;q<pages.length;q++)if(pages[q].page_id===decodeURI(doc.name))found=pages[q];
                if(!found)throw Error('Không tìm thấy trang trong project');var lines=['BẢN NHÁP — chưa kiểm chứng, không tự chấp nhận hay đưa vào typeset.'];
                for(var q2=0;q2<found.mapping.length;q2++){var m=found.mapping[q2],info=found.review[q2];lines.push(m.id+' ['+info.translation_status+' / OCR '+info.source_status+' / flag '+(info.flags.join(', ')||'không')+']\n'+m.translation);}
                var r=new Window('dialog','Bản dịch nháp — '+decodeURI(doc.name));var t=r.add('edittext',undefined,lines.join('\n\n'),{multiline:true,scrolling:true,readonly:true});t.preferredSize=[700,500];r.add('button',undefined,'Đóng',{name:'ok'});r.show();
            }catch(e){alert(e.message);}};
            applyPage.onClick=function(){try{
                var data=loadProject(),run=latestRun(data),doc=selectedDoc(),result=rpc({operation:'translation_mapping',project:project,run_id:run.id}).data.pages, found=null;
                for(var n=0;n<result.length;n++)if(result[n].page_id===decodeURI(doc.name))found=result[n];
                if(!found)throw Error('Không tìm thấy trang trong project');
                var manifest=new File(found.manifest),saved=MJSON.parse(MTA.read(manifest));MTA.validateManifest(saved,doc.width.as('px'),doc.height.as('px'));
                if(found.mapping.length!==found.required_count)throw Error('Trang còn vùng chưa được chấp nhận hoặc nguồn đã thay đổi.');
                var verifyFolder=MTA.mkdir(root.fsName+'/work/pages/'+MTA.unique());
                var verifySnapshot=MTA.snapshot(doc,verifyFolder);
                try { rpc({operation:'translation_verify_page',manifest:manifest.fsName,snapshot:verifySnapshot.fsName}); }
                finally {
                    try { if (verifySnapshot.exists && verifySnapshot.remove) verifySnapshot.remove(); } catch (_) {}
                    try { if (verifyFolder.exists && verifyFolder.remove) verifyFolder.remove(); } catch (_) {}
                }
                var chosen=MTA.savedEngine(null,null,saved);selectSavedEngine(chosen);
                state={doc:doc,folder:manifest.parent,manifestPath:manifest.fsName,data:saved,mapping:found.mapping,translationText:translation.text,offline:false,engine:chosen};
                note.text='Đã đưa mapping đã duyệt vào trang hiện tại. Bấm Typeset và kiểm tra mapping.';
                dlg.close();
            }catch(e){alert(e.message);}};
            dlg.center();dlg.show();
        }); };
        openText.onClick = function () {
            var filters = /windows/i.test($.os)
                ? 'Bản dịch TXT/DOCX/XLSX:*.txt;*.docx;*.xlsx'
                : function (entry) { return entry instanceof Folder || /\.(txt|docx|xlsx)$/i.test(entry.name); };
            var file = File.openDialog('Chọn bản dịch TXT/DOCX/XLSX', filters); if (!file) return;
            run(function () {
                translation.text = rpc({operation: 'import', path: file.fsName}).text;
            });
        };
        openTranslations.onClick = function () {
            var folder = Folder.selectDialog('Thư mục TXT/DOCX/XLSX (ưu tiên bản _polished)'); if (!folder) return;
            run(function () {
                var imported = rpc({operation:'import', path:folder.fsName}); translation.text=imported.text;
                tick('Đã nhập '+imported.files.length+' bản dịch; ghép theo số tên file ảnh.');
            });
        };
        importResult.onClick = function () {
            var file = File.openDialog('Chọn manifest.json đã tiền xử lý'); if (!file) return;
            run(function () {
                var doc = selectedDoc(), data = MJSON.parse(MTA.read(file));
                MTA.validateManifest(data, doc.width.as('px'), doc.height.as('px'));
                var queuedFile=new File(file.parent.fsName+'/translation_review.json'), queued=null;
                if(queuedFile.exists){
                    var pending=MJSON.parse(MTA.read(queuedFile));
                    if(pending.manifest && new File(pending.manifest).fsName===file.fsName)queued=pending;
                }
                if(queued){
                    if(decodeURI(doc.name)!==queued.source)throw Error('Hãy mở đúng trang '+queued.source+' trước khi nhập kết quả chờ duyệt.');
                    if(!translation.text.replace(/\s/g,'')){
                        var queuedLines=[];
                        for(var qi=0;qi<queued.translations.length;qi++)queuedLines.push(queued.translations[qi].replace(/\r?\n/g,'\\n'));
                        translation.text='[Trang '+queued.translation_page+']\n'+queuedLines.join('\n');
                    }
                }
                var pinned=MTA.savedEngine(null,queued,data);state=null;selectSavedEngine(pinned);
                var offline=!queued && pinned.id==='baseline';
                if(!offline && (!new File(file.parent.fsName+'/original.png').exists || !new Folder(file.parent.fsName+'/masks').exists))throw Error('Thiếu ảnh gốc hoặc thư mục masks của manifest; hãy scan lại ảnh gốc.');
                state = {doc: doc, folder: file.parent, manifestPath: file.fsName, data: data, mapping: null, offline: offline, engine:pinned};
                modelBatch.value=false;syncInputs();
                alert(offline ? 'Đã nhập Baseline offline; chỉ dùng overlay tiền xử lý khớp mapping đã duyệt.' : 'Đã mở dữ liệu với engine '+pinned.id+' '+pinned.version+'. Preview/clean tiếp tục qua backend với đúng engine đã lưu.');
                review(state, currentLines(),batchCleanOnly.value);
            });
        };
        function showEnginePreview(result){
            if(!result.images)throw Error('Backend chưa hỗ trợ preview engine; cập nhật đủ bộ source.');
            var dialog=new Window('dialog','Preview engine '+result.engine_id+' — '+result.version);dialog.orientation='column';dialog.alignChildren='center';
            dialog.add('statictext',undefined,'Gốc / mask / clean của đúng engine. Chỉ xem trước, chưa thêm layer hoặc sửa ảnh gốc.');
            var picture=dialog.add('image',undefined,new File(result.images.clean));picture.maximumSize=[540,600];
            var choices=dialog.add('group');
            function button(label,path){var b=choices.add('button',undefined,label);b.onClick=function(){picture.image=ScriptUI.newImage(new File(path));dialog.layout.layout(true);};}
            button('Ảnh gốc',result.images.original);button('Mask engine',result.images.mask);button('Clean engine',result.images.clean);
            choices.add('button',undefined,'Đóng',{name:'ok'});dialog.center();dialog.show();
        }
        previewEngine.onClick=function(){run(function(){
            if(alreadyClean.value || modelBatch.value)throw Error('Preview engine không dùng cùng chế độ đã clean hoặc mask toàn trang.');
            var s=ensureState();if(s.offline)throw Error('Manifest Baseline offline chỉ nhập overlay; scan ảnh để xem thử engine.');
            var chosen=s.engine || selectedEngine();
            var mapping=MTA.enginePreviewMapping(s.data.regions,s.mapping || s.data.mapping,chosen.id);
            tick('Xem thử engine '+chosen.id+'…',30);
            var result=rpc({operation:'run_engine',engine_id:chosen.id,engine_version:chosen.version,manifest:s.manifestPath,mapping:mapping,preview:true});
            showEnginePreview(result);tick('Đã xem thử '+chosen.id+MTA.cleanResultSummary(result),100);
        });};
        MTARedrawTools.install({root:root,rpc:rpc,tick:tick,run:run,selectedDoc:selectedDoc,
            coverButton:coverRedraw,titleButton:titleRedraw,
            hardRedrawButton:hardRedraw,sfxButton:sfxAssist,headerMenuButton:headerMenuAssist,
            getManifestPath:function(){return state&&state.manifestPath?state.manifestPath:null;},
            getAvailableFonts:function(){return fontIds;},
            getStyleProfile:function(){return selectedStyleProfile()?MTAStyles.copy(selectedStyleProfile()):null;},
            getTitleFont:function(){return boxFont&&boxFont.selection?fontIds[boxFont.selection.index]:'000SamaritanTB';},
            invalidate:function(){state=null;},
            closeWindow:function(){win.close();}});
        testModel.onClick = function () { run(function () {
            if(currentEngineId()!=='baseline' || alreadyClean.value || !modelExperimentReady())throw Error('Công cụ thử model chỉ dùng với Baseline và đủ model/dependency.');
            var doc=selectedDoc(), folder=MTA.mkdir(root.fsName+'/work/model_previews/'+MTA.unique());
            tick('Xuất ảnh để thử model…',10);
            var input=MTA.snapshot(doc,folder);
            tick('Đang chạy model thử; LaMa có thể mất một lúc…',25);
            var methods=['ctd','mask','koharu','hybrid'];
            var result=rpc({operation:'model_preview',input:input.fsName,out:folder.fsName+'/result',method:methods[maskChoice.selection.index],inpaint:inpaintMethod(),lama:inpaintMethod()==='lama',protect_faces:protectFaces.value});
            var dialog=new Window('dialog','Xem thử AI clean — '+doc.name);dialog.orientation='column';dialog.alignChildren='center';
            dialog.add('statictext',undefined,'Chỉ xem thử. Đỏ = mask. Nghi còn chữ/nét tranh: '+(result.quality ? result.quality.suspect_count : '?')+' vùng.');
            var picture=dialog.add('image',undefined,new File(result.images.clean));picture.maximumSize=[540,600];
            var choices=dialog.add('group');
            var original=choices.add('button',undefined,'Ảnh gốc');
            var mask=choices.add('button',undefined,'Mask màu đỏ');
            var cleaned=choices.add('button',undefined,'Kết quả clean');
            choices.add('button',undefined,'Đóng',{name:'ok'});
            function showImage(path){picture.image=ScriptUI.newImage(new File(path));dialog.layout.layout(true);}
            original.onClick=function(){showImage(result.images.original);};
            mask.onClick=function(){showImage(result.images.mask);};
            cleaned.onClick=function(){showImage(result.images.clean);};
            dialog.center();dialog.show();
            tick('Đã tạo bản xem thử. Ảnh gốc và clean chương không thay đổi.',100);
        }); };
        scan.onClick = function () { run(function () { state = detect(selectedDoc()); review(state, currentLines()); tick('Đã kiểm tra ' + state.data.regions.length + ' vùng.', 100); }); };
        clean.onClick = function () { run(function () { var s = ensureState(); review(s, currentLines(), true); build(s, true, false, true); }); };
        typeset.onClick = function () { run(function () { var s = ensureState(); review(s, currentLines()); build(s, false, true, true); }); };
        function loadPendingLog(file) {
            var rows = MJSON.parse(MTA.read(file)), found = [];
            if (!(rows instanceof Array)) throw Error('Log chương không hợp lệ');
            for (var n = 0; n < rows.length; n++)
                if (rows[n].status === 'review_required' && rows[n].manifest) found.push(rows[n]);
            pendingPages = found; pendingLog = file;
            pendingButton.text = 'Trang chờ duyệt (' + found.length + ')';
            pendingButton.enabled = found.length > 0;
        }
        // Restore the latest batch queue after the window or Photoshop closes.
        function restoreLatestQueue() {
            var previousLogs = outputFolder.exists ? outputFolder.getFiles('batch_*.json') : [];
            previousLogs.sort(function(a,b) { return b.modified.getTime() - a.modified.getTime(); });
            if (previousLogs.length) { try { loadPendingLog(previousLogs[0]); return; } catch (_) {} }
            pendingPages = []; pendingLog = null; pendingButton.text = 'Trang chờ duyệt (0)'; pendingButton.enabled = false;
        }
        restoreLatestQueue();
        pendingButton.onClick = function () {
            var dialog = new Window('dialog', 'Các trang chờ xử lý'); dialog.orientation = 'column'; dialog.alignChildren = 'fill';
            dialog.add('statictext', undefined, 'Chọn một trang để duyệt, hoặc xử lý tự động theo thứ tự hiện có.');
            var choices = dialog.add('listbox', undefined, [], {multiselect:false}); choices.preferredSize = [520, 170];
            for (var n = 0; n < pendingPages.length; n++) choices.add('item', pendingPages[n].source + ' — ' + pendingPages[n].regions + ' vùng / ' + pendingPages[n].lines + ' câu');
            if (pendingPages.length) choices.selection = 0;
            dialog.add('statictext', undefined, 'Vẫn làm tất cả: hiện chữ trên vùng chưa clean; câu thiếu vùng đặt giữa trang.');
            var buttons = dialog.add('group'), action = '';
            var doReview = buttons.add('button', undefined, 'Duyệt trang đã chọn');
            var doAuto = buttons.add('button', undefined, 'Vẫn làm trang đã chọn');
            var doAll = buttons.add('button', undefined, 'Vẫn làm tất cả');
            buttons.add('button', undefined, 'Đóng', {name:'cancel'});
            doReview.onClick = function () { action = 'review'; dialog.close(1); };
            doAuto.onClick = function () { action = 'auto'; dialog.close(1); };
            doAll.onClick = function () { action = 'all'; dialog.close(1); };
            if (dialog.show() !== 1 || !choices.selection) return;
            var selectedIndex = choices.selection.index;
            run(function () {
              function processPending(selectedIndex, action) {
                var entry = pendingPages[selectedIndex];
                var manifest = new File(entry.manifest), queueFile = new File(manifest.parent.fsName + '/translation_review.json');
                if (!manifest.exists || !queueFile.exists) throw Error('Không tìm thấy dữ liệu chờ duyệt của ' + entry.source);
                var queued = MJSON.parse(MTA.read(queueFile)), data = MJSON.parse(MTA.read(manifest));
                if (!queued.manifest || new File(queued.manifest).fsName !== manifest.fsName || queued.source !== entry.source)
                    throw Error('Dữ liệu chờ duyệt không khớp trang ' + entry.source);
                var doc = null, ownsDoc = false;
                for (var d = 0; d < app.documents.length; d++) {
                    var candidate = app.documents[d];
                    if (decodeURI(candidate.name) !== entry.source) continue;
                    if (entry.source_path) { try { if (candidate.fullName.fsName !== new File(entry.source_path).fsName) continue; } catch (_) { continue; } }
                    doc = candidate; break;
                }
                if (!doc && entry.source_path && new File(entry.source_path).exists) { doc = app.open(new File(entry.source_path)); ownsDoc = true; }
                if (!doc) throw Error('Hãy mở ảnh gốc ' + entry.source + ' trong Photoshop rồi thử lại.');
                try {
                    MTA.validateManifest(data, doc.width.as('px'), doc.height.as('px'));
                    var s = {doc:doc, folder:manifest.parent, manifestPath:manifest.fsName, data:data, mapping:null,
                             translationText:null, offline:false, reviewLines:queued.translations.slice(0), visibleFallback:action === 'all', experimentalClean:entry.experimental_clean || null, engine:MTA.savedEngine(entry,queued,data)};
                    if (action === 'review') review(s, s.reviewLines);
                    else {
                        s.mapping = [];
                        for (var i = 0; i < data.regions.length; i++)
                            s.mapping.push({id:data.regions[i].id, translation:s.reviewLines[i] || '', clean:true, force:false});
                        s.allowOmitted = true;
                    }
                    var saved = build(s, false, true, false);
                    var rows = MJSON.parse(MTA.read(pendingLog));
                    for (var r = 0; r < rows.length; r++) if (rows[r].manifest === entry.manifest && rows[r].status === 'review_required') {
                        rows[r].status = (s.omittedTranslations.length || s.manualText.length || s.cleanResult.skipped.length || s.layoutFallback.length || s.experimentalClean) ? 'partial' : 'processed';
                        rows[r].psd = s.savedFiles.psd || null; rows[r].pdf = s.savedFiles.pdf || null; rows[r].review_action = action;
                        rows[r].unmapped_translation_indexes = s.omittedTranslations;
                        rows[r].manual_text_ids = s.manualText; rows[r].clean_skipped = s.cleanResult.skipped;
                        rows[r].visible_over_uncleaned = [];
                        rows[r].layout_fallback = s.layoutFallback;
                        rows[r].clean_error = s.cleanError || null;
                        rows[r].experimental_clean = s.experimentalClean || null; rows[r].clean_quality = s.cleanResult.quality || null;
                        rows[r].clean_mask_pixels = s.cleanResult.mask_pixels || 0;
                        rows[r].clean_region_results=s.cleanResult.region_results || [];rows[r].clean_review_ids=s.cleanResult.review_ids || [];rows[r].clean_counts=s.cleanResult.counts || null;
                        rows[r].engine_id=s.cleanResult.engine_id || null;rows[r].engine_version=s.cleanResult.version || null;rows[r].clean_trace=s.cleanResult.trace || null;
                        rows[r].ui_version=MTA.uiVersion;
                        break;
                    }
                    MTA.write(pendingLog, MJSON.stringify(rows));
                    pendingPages.splice(selectedIndex, 1); pendingButton.text = 'Trang chờ duyệt (' + pendingPages.length + ')';
                    if (action !== 'all') alert('Đã lưu: ' + saved + '\nCâu chưa ghép lưu thành layer ẩn: ' + s.omittedTranslations.length + (s.experimentalClean ? '\nChữ hiện cần kiểm tra clean AI: ' : '\nVùng cần clean tay: ') + s.manualText.length);
                } finally { if (ownsDoc && doc) doc.close(SaveOptions.DONOTSAVECHANGES); }
              }
              if (action === 'all') {
                  var batch = pendingPages.slice(0), failures = [], succeeded = 0;
                  for (var bi = 0; bi < batch.length && !cancelled; bi++) {
                      var at = -1;
                      for (var pi = 0; pi < pendingPages.length; pi++) if (pendingPages[pi].manifest === batch[bi].manifest) { at = pi; break; }
                      if (at < 0) continue;
                      try { processPending(at, 'all'); succeeded++; }
                      catch (error) { if (cancelled) break; failures.push(batch[bi].source + ': ' + String(error.message || error)); }
                  }
                  alert('Đã xử lý ' + succeeded + '/' + batch.length + ' trang. Vùng chưa clean và chữ đặt giữa trang cần chỉnh sau.' + (failures.length ? '\nCòn lỗi, vẫn giữ trong hàng chờ:\n' + failures.join('\n') : ''));
              } else processPending(selectedIndex, action);
            });
        };
        chapter.onClick = function () { run(function () {
            if (!savePsd.value && !savePdf.value) throw Error('Chọn ít nhất một định dạng lưu: PSD hoặc Photoshop PDF.');
            if (modelBatch.value && alreadyClean.value) throw Error('Bỏ chọn Trang đã clean thủ công để dùng AI clean toàn trang.');
            if (modelBatch.value && selectedEngine().id !== 'baseline') throw Error('Không thể dùng engine đã chọn cùng chế độ mask toàn trang.');
            if (modelBatch.value && reviewAll.value) throw Error('AI clean toàn trang không dùng lựa chọn clean từng vùng. Bỏ chọn kiểm tra/duyệt từng trang để chạy chế độ này.');
            if (!batchCleanOnly.value) options();
            var modelMethods=['ctd','mask','koharu','hybrid'];
            var experimentalClean=modelBatch.value ? {method:modelMethods[maskChoice.selection.index], lama:inpaintMethod()==='lama', inpaint:inpaintMethod(), protect_faces:!!protectFaces.value} : null;
            var parsed = translations(), sources = [], files = false, log = [], folder;
            if (inputFolder) {
                sources = inputFolder.getFiles(function (f) { return f instanceof File && MTA.sourceNameAllowed(f.name); });
                sources.sort(function (a, b) {
                    var aa = decodeURI(a.name).match(/\d+|\D+/g), bb = decodeURI(b.name).match(/\d+|\D+/g);
                    for (var k = 0; k < Math.min(aa.length, bb.length); k++) {
                        var av = /^\d+$/.test(aa[k]) ? Number(aa[k]) : aa[k].toLowerCase();
                        var bv = /^\d+$/.test(bb[k]) ? Number(bb[k]) : bb[k].toLowerCase();
                        if (av < bv) return -1; if (av > bv) return 1;
                    } return aa.length - bb.length;
                }); files = true;
            } else sources = docs.slice(0);
            if (!sources.length) throw Error('Không có trang để xử lý');
            if (!batchCleanOnly.value && sources.length > 1 && !parsed.marked) throw Error('Nút này dùng bản dịch đã nhập và cần đánh dấu [PAGE 1], [PAGE 2]… cho từng trang. Nếu muốn OCR, dịch và chèn tự động, dùng nút Bắt đầu ở tab Tự động.');
            var order = [];
            for (var x = 0; x < sources.length; x++) order.push((x+1) + '. ' + decodeURI(sources[x].name) + ' ← bản dịch trang ' + MTA.translationKey(parsed,sources[x].name,x));
            if (!MTA.confirmChapter(order, (aiDetector.value ? 'AI local' : 'OpenCV') + (experimentalClean ? ' | Clean toàn trang: '+maskChoice.selection.text+(' + '+useLama.selection.text) : ''), experimentalClean ? 'Mask toàn trang có thể xóa nhầm tranh; mọi trang cần kiểm tra.' : (reviewAll.value ? 'Kiểm tra mapping từng trang.' : 'Tự động khi khớp mapping; vùng khó để sửa tay.'))) return;
            pendingPages = [];
            folder = MTA.mkdir(outputFolder.fsName);
            var logFile = new File(folder.fsName + '/batch_' + MTA.unique() + '.json');
            var layoutReviewCount=0,resumed=0,good = 0,reviewPages=0,manualLayers=0,noTranslation=0,withoutWarnings=0,omittedLines=0;
            var batchStarted=(new Date()).getTime(), finished={};
            // Resume: a batch of 100-200 pages can be interrupted; offer to keep finished pages.
            var oldLogs=folder.getFiles('batch_*.json');oldLogs.sort(function(a,b){return b.modified.getTime()-a.modified.getTime();});
            if(oldLogs.length){
                try{
                    var previous=MJSON.parse(MTA.read(oldLogs[0])),done=MTA.finishedPages(previous),count=0;
                    for(var dk in done)count++;
                    if(count && confirm('Log gần nhất đã xong '+count+' trang. Tiếp tục và bỏ qua các trang đó?\n(Chọn Không để làm lại từ đầu.)')){
                        finished=done;for(var fk in done)log.push(done[fk]);
                    }
                }catch(_){}
            }
            for (var j = 0; j < sources.length; j++) {
                var estimate = j ? ' — ước tính còn ' + Math.ceil(((new Date()).getTime()-batchStarted)*(sources.length-j)/j/60000) + ' phút' : '';
                if (!tick('Trang ' + (j+1) + '/' + sources.length + estimate, 100*j/sources.length)) break;
                var pageStarted=(new Date()).getTime();
                var doc = null, ownsDoc = false, s = null;
                if(finished[decodeURI(sources[j].name)]){resumed++;continue;}
                try {
                    var sourceKey=MTA.translationKey(parsed,sources[j].name,j);
                    if(!batchCleanOnly.value && parsed.filename_pages && parsed.pages[sourceKey] === undefined){
                        noTranslation++;
                        log.push({page:j+1,source:decodeURI(sources[j].name),ok:true,status:'skipped_no_translation',psd:null,translation_page:sourceKey});
                        continue;
                    }
                    if (files) {
                        for (var opened = 0; opened < app.documents.length; opened++) {
                            try { if (app.documents[opened].fullName.fsName === sources[j].fsName) doc = app.documents[opened]; } catch (_) {}
                        }
                        if (!doc) { doc = app.open(sources[j]); ownsDoc = true; }
                    } else doc = sources[j];
                    var s = detect(doc); s.experimentalClean=experimentalClean;
                    var pageKey=MTA.translationKey(parsed,sources[j].name,j);
                    var pageLines = parsed.pages[pageKey] || [], extraText = s.data.extra_text_regions || 0, needsReview = batchCleanOnly.value ? reviewAll.value : (reviewAll.value || extraText > 0 || pageLines.length !== s.data.regions.length);
                    if(!batchCleanOnly.value && !reviewAll.value && skipMismatch.value && (extraText > 0 || pageLines.length !== s.data.regions.length)){
                        reviewPages++;
                        MTA.write(new File(s.folder.fsName+'/translation_review.json'),MJSON.stringify({source:decodeURI(sources[j].name),translation_page:pageKey,translations:pageLines,manifest:s.manifestPath,engine:s.engine}));
                        var sourcePath = null;
                        try { sourcePath = files ? sources[j].fsName : doc.fullName.fsName; } catch (_) {}
                        var pendingEntry = {page:j+1,source:decodeURI(sources[j].name),source_path:sourcePath,ok:true,status:'review_required',psd:null,detector:s.data.detector,translation_page:pageKey,regions:s.data.regions.length,lines:pageLines.length,manifest:s.manifestPath,experimental_clean:experimentalClean,engine:s.engine};
                        log.push(pendingEntry); pendingPages.push(pendingEntry);
                        continue;
                    }
                    var regionIndex;
                    s.reviewLines=pageLines.slice(0);
                    if (needsReview) review(s, pageLines, batchCleanOnly.value);
                    else {
                        s.mapping = [];
                        for (regionIndex = 0; regionIndex < s.data.regions.length; regionIndex++)
                            s.mapping.push({id: s.data.regions[regionIndex].id, translation: batchCleanOnly.value ? '' : pageLines[regionIndex], clean: true, force: false});
                    }
                    var path = build(s, batchCleanOnly.value, true, false); good++;
                    manualLayers+=s.manualText.length;layoutReviewCount+=(s.layoutReview||[]).length;
                    omittedLines+=s.omittedTranslations.length;
                    var partial=s.manualText.length || s.omittedTranslations.length || s.cleanResult.skipped.length || !!experimentalClean;
                    if(!partial)withoutWarnings++;
                    log.push({page: j+1, source: decodeURI(sources[j].name), ok: true, status:partial?'partial':'processed', psd: s.savedFiles.psd || null, pdf: s.savedFiles.pdf || null, output_color_mode:s.outputColorMode, output_color_profile:s.outputColorProfile, manifest:s.manifestPath, detector:s.data.detector || 'opencv', translation_page: batchCleanOnly.value ? null : pageKey, translation_lines:pageLines.length, unmapped_translation_indexes:s.omittedTranslations, manual_text_ids:s.manualText,layout_review:s.layoutReview||[], clean_result_schema:s.cleanResult.result_schema || null, clean_region_results:s.cleanResult.region_results || [], clean_review_ids:s.cleanResult.review_ids || [], clean_counts:s.cleanResult.counts || null, clean_applied:s.cleanResult.applied, clean_skipped:s.cleanResult.skipped, clean_blocked:s.cleanResult.blocked || {}, clean_skip_reason_codes:s.cleanResult.skip_reason_codes || {}, clean_trace:s.cleanResult.trace || null, clean_mask:s.cleanResult.mask || null, engine_id:s.cleanResult.engine_id || null, engine_version:s.cleanResult.version || null, scan_hardware:s.data.hardware || null, clean_hardware:s.cleanResult.hardware || null, experimental_clean:experimentalClean, clean_mask_pixels:s.cleanResult.mask_pixels || 0, clean_quality:s.cleanResult.quality || null});
                } catch (e) {
                    if (e.workerUnresponsive) throw e;
                    if (!cancelled && s && /không vừa/.test(String(e.message))) {
                        var failedPath=null;try{failedPath=files?sources[j].fsName:doc.fullName.fsName;}catch(_){}
                        var failedLines=parsed.pages[MTA.translationKey(parsed,sources[j].name,j)] || [];
                        MTA.write(new File(s.folder.fsName+'/translation_review.json'),MJSON.stringify({source:decodeURI(sources[j].name),translations:failedLines,manifest:s.manifestPath,engine:s.engine}));
                        var fitPending={page:j+1,source:decodeURI(sources[j].name),source_path:failedPath,ok:true,status:'review_required',psd:null,
                            manifest:s.manifestPath,regions:s.data.regions.length,lines:failedLines.length,error:String(e.message),experimental_clean:experimentalClean,engine:s.engine};
                        log.push(fitPending);pendingPages.push(fitPending);reviewPages++;
                    } else log.push({page: j+1, source: decodeURI(sources[j].name), ok: false, detector:aiDetector.value?'ai':'opencv', error: e.message});
                    if (cancelled) break;
                } finally {
                    if (ownsDoc && doc) doc.close(SaveOptions.DONOTSAVECHANGES);
                    try { app.purge(PurgeTarget.ALLCACHES); } catch (_) {}
                    if (log.length && log[log.length-1].page === j+1) {
                        log[log.length-1].seconds = Math.round(((new Date()).getTime()-pageStarted)/100)/10;
                        log[log.length-1].ui_version=MTA.uiVersion;
                    }
                    MTA.write(logFile, MJSON.stringify(log));
                }
            }
            state = null;
            pendingLog = logFile;
            pendingButton.text = 'Trang chờ duyệt (' + pendingPages.length + ')';
            tick('Đã lưu ' + good + '/' + sources.length + ' trang; không cảnh báo: '+withoutWarnings+'; có cảnh báo: '+(good-withoutWarnings)+'; trang chờ ghép: '+reviewPages+(experimentalClean?'; chữ hiện cần kiểm tra AI: ':'; chữ ẩn cần clean: ')+manualLayers+'; chữ cần rà soát cỡ/độ lấp: '+layoutReviewCount+'; bỏ qua vì đã xong: '+resumed+'; câu chưa ghép: '+omittedLines+'; thiếu bản dịch: '+noTranslation+'. Log: ' + logFile.fsName, 100);
            alert(status.text);
        }); };
        cancelButton.onClick = function () { cancelled = true; status.text = 'Đang hủy tại điểm an toàn…'; };
        close.onClick = function () { if (!busy) win.close(); };
        win.onClose = function () { if (busy) { cancelled = true; return false; } return true; };

        // ---------- Tab "Tự động": the one screen a non-technical user needs ----------
        // Choose a folder, press Start, do something else. The machine tries three sample pages first
        // (a hopeless run is caught in minutes), then runs the whole volume unattended and reports.
        var EASY_KEY_ENV='MANGA_TRANSLATION_API_KEY', easyFolder=null, easyPageNames=null, lastReportHtml=null, easySuggestedName='';
        var easyIntro=easyTab.add('statictext',undefined,'Dịch và chèn chữ cho cả thư mục hoặc các trang đã chọn. Bấm Bắt đầu để chạy thử tối đa 3 trang, rồi xử lý phạm vi đã chọn.',{multiline:true});
        easyIntro.preferredSize=[740,42];
        var easyFolderRow=easyTab.add('group');
        var easyChoose=easyFolderRow.add('button',undefined,'1. Chọn thư mục truyện');
        var easyPickPages=easyFolderRow.add('button',undefined,'Chọn trang…');easyPickPages.enabled=false;
        var easyFolderInfo=easyFolderRow.add('statictext',undefined,'Chưa chọn thư mục');easyFolderInfo.characters=52;
        var easyOutRow=easyTab.add('group');
        var easyOutChoose=easyOutRow.add('button',undefined,'Đổi thư mục lưu kết quả');
        var easyOutInfo=easyOutRow.add('statictext',undefined,'Kết quả sẽ lưu cạnh thư mục truyện (chưa chọn thư mục truyện)');easyOutInfo.characters=62;
        var easyNameRow=easyTab.add('group');easyNameRow.add('statictext',undefined,'Tên bộ truyện:');
        var easyName=easyNameRow.add('edittext',undefined,'');easyName.characters=30;
        easyName.onChange=function(){selectSeriesByName(easyName.text);};
        easyNameRow.add('statictext',undefined,'Chế độ:');
        var easyMode=easyNameRow.add('dropdownlist',undefined,['Nhanh (chỉ chữ, không gửi ảnh)','Cân bằng (cắt cận bóng — khuyên dùng)','Chất lượng (ảnh cả trang, tốn hơn)']);easyMode.selection=1;
        var easyEngineRow=easyTab.add('group');easyEngineRow.add('statictext',undefined,'Engine xoá chữ:');
        var easyEngineChoice=easyEngineRow.add('dropdownlist',undefined,['Tự động (khuyên dùng)']);easyEngineChoice.selection=0;easyEngineChoice.preferredSize.width=430;
        var easyEnvButton=easyEngineRow.add('button',undefined,'Kiểm tra môi trường');
        var easyPlan=easyTab.add('statictext',undefined,'Đang kiểm tra môi trường…',{multiline:true});easyPlan.preferredSize=[740,70];
        var easyHostRow=easyTab.add('group');var easyHostLabel=easyHostRow.add('statictext',undefined,'Host (địa chỉ API):');easyHostLabel.characters=17;
        var easyHost=easyHostRow.add('edittext',undefined,'https://api.vilao.ai/v1');easyHost.characters=48;
        var easyModelRow=easyTab.add('group');var easyModelLabel=easyModelRow.add('statictext',undefined,'Tên model:');easyModelLabel.characters=17;
        var easyModelName=easyModelRow.add('edittext',undefined,'');easyModelName.characters=48;
        easyModelName.helpTip='Nhập chính xác ID model từ nhà cung cấp API (ví dụ: deepseek-chat, claude-sonnet-4-5, gemini-2.5-flash). Lần sau tự nhớ.';
        easyModelRow.add('statictext',undefined,'Lý luận:');
        var easyThinkingModes=['auto','adaptive','disabled','default','enabled','adaptive_max'];
        var easyThinking=easyModelRow.add('dropdownlist',undefined,['Tự động theo model','Bật thích ứng','Tắt','Theo mặc định API','Bật kiểu cũ','Thích ứng · Max']);easyThinking.selection=0;
        easyThinking.helpTip='Tự động bật thích ứng với model suy luận hiện đại (Gemini, Claude, GPT-5, o3, DeepSeek, Qwen3). Nếu API không hỗ trợ, công cụ tự bỏ an toàn.';
        var easyReviewRow=easyTab.add('group');var easyReviewLabel=easyReviewRow.add('statictext',undefined,'Model biên tập:');easyReviewLabel.characters=17;
        var easyReviewModel=easyReviewRow.add('edittext',undefined,'');easyReviewModel.characters=48;
        easyReviewModel.helpTip='Tuỳ chọn: nhập model mạnh hơn để rà xưng hô & văn phong sau mỗi nhóm (để trống = dùng chung Tên model ở trên).';
        easyReviewRow.add('statictext',undefined,'Lý luận:');
        var easyReviewThinkingModes=['','adaptive','disabled','default','enabled','adaptive_max'];
        var easyReviewThinking=easyReviewRow.add('dropdownlist',undefined,['Theo model dịch','Bật thích ứng','Tắt','Theo mặc định API','Bật kiểu cũ','Thích ứng · Max']);easyReviewThinking.selection=0;
        easyReviewThinking.helpTip='Mức suy luận riêng cho lượt biên tập (dialogue review).';
        var easyKeyRow=easyTab.add('group');var easyKeyLabel=easyKeyRow.add('statictext',undefined,'API key:');easyKeyLabel.characters=17;
        var easyKey=easyKeyRow.add('edittext',undefined,'',{noecho:true});easyKey.characters=48;
        var easyKeyInfo=easyTab.add('statictext',undefined,'Đang kiểm tra API key…');easyKeyInfo.characters=90;
        var easyActions=easyTab.add('group');
        var easyStart=easyActions.add('button',undefined,'2. Bắt đầu: thử rồi chạy');
        var easyTry=easyActions.add('button',undefined,'Chỉ thử tối đa 3 trang');
        var easyDirect=easyActions.add('button',undefined,'Chạy cả chương ngay');
        easyDirect.helpTip='Chạy OCR, dịch, clean và chèn ngay, không chạy thử ba trang hay chấm preflight.';
        var easySupervised=easyActions.add('button',undefined,'Chạy dài tự phục hồi (macOS)');
        easySupervised.helpTip='Giám sát độc lập, khởi động lại Photoshop sau mỗi nhóm đã lưu hoặc khi crash. Hãy đóng mọi tài liệu Photoshop trước khi chạy.';
        var easyAfter=easyTab.add('group');
        var easyReport=easyAfter.add('button',undefined,'Mở báo cáo gần nhất');easyReport.enabled=false;
        var easyReview=easyAfter.add('button',undefined,'3. Rà soát nhanh trong Photoshop');
        var easyFeedbackImport=easyAfter.add('button',undefined,'Nhập sửa tay (P2)…');
        var easySavedDraft=easyAfter.add('button',undefined,'Xuất nháp từ bản dịch đã lưu…');
        easySavedDraft.helpTip='Tạo PDF giữ layer trong thư mục nháp riêng và ghi các vùng cần sửa. Không gọi API.';
        easyFeedbackImport.helpTip='Mở hộp thoại đối soát danh sách bản sửa Photoshop (.json) hoặc sidecar (.lettering.json) để duyệt nghĩa, duyệt lettering hoặc chỉ ghi nhận.';
        var easyPdfRow=easyTab.add('group');easyPdfRow.add('statictext',undefined,'Kiểu PDF:');
        var easyPdfKind=easyPdfRow.add('dropdownlist',undefined,['Giữ layer (nặng, sửa lại được)','Phẳng (nhẹ, chỉ xem hoặc in)']);easyPdfKind.selection=0;
        easyPdfKind.helpTip='PDF giữ layer nhúng cả PSD nên nặng (một trang lớn có thể hơn 40 MB). PDF phẳng chỉ khoảng vài MB nhưng không sửa lại được.';
        easyPdfRow.add('statictext',undefined,'Màu xuất:');
        var easyColor=easyPdfRow.add('dropdownlist',undefined,colorChoices);easyColor.selection=0;easyColor.preferredSize.width=300;
        easyColor.helpTip=colorMode.helpTip;
        var easyKeepPsd=easyTab.add('checkbox',undefined,'Lưu thêm file PSD (nặng hơn; mặc định chỉ lưu Photoshop PDF giữ layer)');easyKeepPsd.value=false;
        var easyAutoMemory=easyTab.add('checkbox',undefined,'Tự nối Series Memory đã tạo sẵn theo tên bộ truyện (ở thư mục project hoặc cha)');easyAutoMemory.value=true;
        var easyNote=easyTab.add('statictext',undefined,'',{multiline:true});easyNote.preferredSize=[740,84];
        controls.push(easyPdfKind,easyColor,easyChoose,easyPickPages,easyOutChoose,easyEngineChoice,easyEnvButton,easyName,easyMode,easyHost,easyModelName,easyThinking,easyReviewModel,easyReviewThinking,easyKey,easyStart,easyTry,easyDirect,easySupervised,easyReport,easyReview,easyKeepPsd,easyAutoMemory,easySavedDraft);
        function easySay(text){easyNote.text=text;status.text=text;if(!supervisedPath)win.update();}
        function easyRefreshKey(){
            try{
                var k=rpc({operation:'translation_key_status',key_env:EASY_KEY_ENV});
                easyKeyInfo.text=k.present?(k.source==='env'?'Đang dùng API key từ biến môi trường; key này ưu tiên hơn key nhập ở đây.':'Đã có API key lưu trên máy này. Để trống ô API key nếu không muốn đổi.'):'CHƯA CÓ API key: hãy dán key vào ô API key.';
            }catch(e){easyKeyInfo.text='Không kiểm tra được API key.';}
        }
        // Host and model are remembered (not secret); the key goes only to the per-user key file.
        var easySettingsFile=new File('~/.manga_typesetter/easy_settings.json');
        try{if(easySettingsFile.exists){var es=MJSON.parse(MTA.read(easySettingsFile));if(es.base_url)easyHost.text=es.base_url;if(es.model)easyModelName.text=es.model;for(var et=0;et<easyThinkingModes.length;et++)if(es.thinking===easyThinkingModes[et])easyThinking.selection=et;if(es.review_model)easyReviewModel.text=es.review_model;for(var rt=0;rt<easyReviewThinkingModes.length;rt++)if(es.review_thinking===easyReviewThinkingModes[rt])easyReviewThinking.selection=rt;}}catch(_){}
        function easySaveApi(){
            var host=easyHost.text.replace(/^\s+|\s+$/g,''),model=easyModelName.text.replace(/^\s+|\s+$/g,''),rmodel=easyReviewModel.text.replace(/^\s+|\s+$/g,'');
            if(!/^https:\/\/[^\s\/]+/.test(host))throw Error('Host phải bắt đầu bằng https:// (ví dụ https://api.vilao.ai/v1).');
            if(!model)throw Error('Hãy nhập tên model.');
            easyHost.text=host;easyModelName.text=model;easyReviewModel.text=rmodel;
            var dir=new Folder('~/.manga_typesetter');if(!dir.exists)dir.create();
            var savedObj={base_url:host,model:model,thinking:easyThinkingModes[easyThinking.selection.index]};
            if(rmodel)savedObj.review_model=rmodel;
            var rthink=easyReviewThinkingModes[easyReviewThinking.selection.index];
            if(rthink)savedObj.review_thinking=rthink;
            MTA.write(easySettingsFile,MJSON.stringify(savedObj));
            var value=easyKey.text.replace(/^\s+|\s+$/g,'');
            if(value){
                var keyFile=new File(dir.fsName+'/'+EASY_KEY_ENV+'.key');MTA.write(keyFile,value);
                if(!/^windows/i.test($.os))app.system('/bin/chmod 600 '+MTA.shell(keyFile.fsName));
                easyKey.text='';       // the key is not kept on screen once saved
            }
            easyRefreshKey();
            if(lastEnv)easyRenderPlan(lastEnv);
        }
        easyHost.onChange=function(){try{easySaveApi();}catch(e){easySay(e.message);}};
        easyModelName.onChange=easyThinking.onChange=easyReviewModel.onChange=easyReviewThinking.onChange=easyHost.onChange;
        easyKey.onChange=easyHost.onChange;
        var easyOutput=null, lastEnv=null, lastEnvProfile=null;
        function easyOutFolder(sourceKey){
            var base=easyOutput||new Folder(easyFolder.fsName+'/_MangaTypesetter');
            if(!easyPageNames)return base;
            return new Folder(base.fsName+'/trang_da_chon_'+(sourceKey||MTA.sourceProjectKey(easyFolder.fsName,easyFiles())));
        }
        function easyShowOut(){
            try{easyOutInfo.text=easyFolder?'Kết quả lưu vào: '+easyOutFolder().fsName:'Kết quả sẽ lưu cạnh thư mục truyện (chưa chọn thư mục truyện)';}
            catch(e){easyOutInfo.text=e.message;}
        }
        function easyFillEngines(){
            easyEngineChoice.removeAll();
            easyEngineChoice.add('item','Tự động (khuyên dùng): 1107 (an toàn nét vẽ) → AI vẽ lại nền → engine thường');
            for(var i=0;i<engines.length;i++)easyEngineChoice.add('item',engines[i].label+' — '+engines[i].version+(engines[i].ready?'':' [thiếu model]'));
            easyEngineChoice.selection=0;
        }
        // What will actually run, in plain words: detector, OCR, clean engine and the translation model.
        function easyRenderPlan(env,translationProfile){
            translationProfile=translationProfile || lastEnvProfile;
            var lines=env.plan.slice(0),sel=easyEngineChoice.selection?easyEngineChoice.selection.index:0;
            if(sel>0&&engines[sel-1])lines[2]='Xoá chữ: engine '+engines[sel-1].label+' ('+engines[sel-1].id+', '+engines[sel-1].version+')'+(engines[sel-1].ready?'':' — THIẾU MODEL');
            else{
                var autoEng=easyEngineById('1107')||easyEngineById('art_draft')||easyEngineById('baseline');
                if(autoEng)lines[2]='Xoá chữ: tự động → '+autoEng.id+' ('+autoEng.version+')';
            }
            var dIdx=detailChoice.selection?detailChoice.selection.index:1;
            var dName=detailChoice.selection&&detailChoice.selection.text?detailChoice.selection.text:('mức '+dIdx);
            lines.push('Mức quét: '+(aiDetector.value?dName:'opencv/standard')+' · Thứ tự đọc: '+(magiOrder.value?'MAGI':(koharuOrder.value?'Koharu':'OpenCV')));
            var kind=translationProfile&&translationProfile.provider_kind;
            var modeIdx=easyMode.selection?easyMode.selection.index:0;
            var modeTag=modeIdx===2?' (ảnh cả trang, target=page)':(modeIdx===1?' (ảnh cắt cận vùng thoại, target_crop)':' (chỉ chữ, off)');
            if(kind==='local_openai_compatible')lines.push('Dịch Local: '+translationProfile.model+' qua '+translationProfile.base_url);
            else if(kind==='hybrid_openai_compatible')lines.push('Dịch Hybrid: '+translationProfile.local_model+(translationProfile.allow_cloud_fallback===true?' (đã cho phép Cloud khi thiếu model local)':' (Cloud tắt)'));
            else lines.push('Dịch: '+(easyModelName.text||'[chưa nhập model]')+' qua '+easyHost.text+modeTag);
            lines.push('Xưng hô: nhớ thoại trước theo thứ tự; lượt kiểm tra thêm mặc định bật cho project mới (có thể tắt trong Văn phong / xưng hô).');
            var missing=[];for(var i=0;i<env.items.length;i++)if(!env.items[i].ok&&env.items[i].required)missing.push(env.items[i].label);
            easyPlan.text=(missing.length?'THIẾU: '+missing.join('; ')+'. Bấm "Kiểm tra môi trường" để xem cách sửa.\n':'Sẽ chạy:\n')+lines.join('\n');
        }
        function easyEnvCheck(translationProfile){
            var kind=translationProfile&&translationProfile.provider_kind;
            var localOnly=kind==='local_openai_compatible'||(kind==='hybrid_openai_compatible'&&translationProfile.allow_cloud_fallback!==true);
            var env=rpc({operation:'translation_env_check',key_env:translationProfile&&translationProfile.key_env||EASY_KEY_ENV,skip_cloud_key:localOnly}),bad=[];
            lastEnv=env;lastEnvProfile=translationProfile;easyRenderPlan(env,translationProfile);
            for(var i=0;i<env.items.length;i++){var it=env.items[i];if(!it.ok&&it.required)bad.push('- '+it.label+' (thiếu: '+it.missing.join(', ')+')\n  Cách sửa: '+it.fix);}
            return {env:env,bad:bad};
        }
        easyOutChoose.onClick=function(){var f=Folder.selectDialog('Chọn thư mục lưu kết quả');if(!f)return;easyOutput=f;easyShowOut();};
        easyEnvButton.onClick=function(){run(function(){
            var chk=easyEnvCheck(),recommend=[];
            for(var i=0;i<chk.env.items.length;i++){var it=chk.env.items[i];if(!it.ok&&!it.required)recommend.push('- '+it.label+' (thiếu: '+it.missing.join(', ')+')\n  Cách sửa: '+it.fix);}
            alert((chk.bad.length?'Còn thiếu (bắt buộc):\n\n'+chk.bad.join('\n\n'):'Môi trường đủ để chạy.')+(recommend.length?'\n\nNên có thêm:\n\n'+recommend.join('\n\n'):'')+'\n\n'+easyPlan.text);
        });};
        easyEngineChoice.onChange=function(){if(lastEnv)easyRenderPlan(lastEnv);};
        easyMode.onChange=easyEngineChoice.onChange;
        function easyFiles(){return easyFolder?MTA.volumeSourceFiles(easyFolder,easyPageNames):[];}
        // Prefer the AI redraw engine so ordinary bubbles are cleaned, not skipped; redrawn areas are flagged for review.
        function easyEngineById(id){for(var i=0;i<engines.length;i++)if(engines[i].id===id&&engines[i].ready)return {id:id,version:engines[i].version};return null;}
        function easyEngine(){
            var sel=easyEngineChoice.selection?easyEngineChoice.selection.index:0;
            if(sel>0){
                var chosen=engines[sel-1];
                if(!chosen.ready)throw Error('Engine '+chosen.label+' thiếu model: '+(chosen.missing_models||[]).join(', '));
                return {id:chosen.id,version:chosen.version};
            }
            var e=easyEngineById('1107')||easyEngineById('art_draft');
            if(!e){
                // Never fall back silently: without 1107/art_draft models many ordinary bubbles will not be cleaned.
                e=easyEngineById('baseline');
                if(!e)throw Error('Không tìm thấy engine clean. Bấm "Kiểm tra Python" ở tab Nguồn.');
                if(!confirm('Chưa có model cho engine 1107 hoặc AI vẽ lại nền (art_draft), nên máy chỉ dùng engine thường (baseline). Nhiều bong bóng có thể KHÔNG được xoá chữ gốc.\n\nNên tải model trước, rồi mở lại script:\npython manga_typesetter.py download-models --profile all\n\nVẫn tiếp tục với engine thường?'))throw Error('Đã dừng. Hãy tải model rồi chạy lại.');
            }
            return e;
        }
        function easyProfile(project,mode){
            if(dialogueLoadError)throw Error('Không đọc được thư viện văn phong/xưng hô: '+dialogueLoadError);
            var prior={},st,k;
            st=rpc({operation:'translation_load',project:project});
            if(st.profiles.length)prior=st.profiles[st.profiles.length-1].values;
            var seriesName=dialogueSeriesName(),saved=MTADialogue.find(dialogueLibrary,seriesName);
            var p=MTADialogue.merge(prior,!!(st&&st.runs&&st.runs.length),saved);
            p.series_name=seriesName;
            var localOrHybrid=prior.provider_kind==='local_openai_compatible'||prior.provider_kind==='hybrid_openai_compatible';
            if(!localOrHybrid){
                p.base_url=easyHost.text;p.model=easyModelName.text;
                var rm=typeof easyReviewModel!=='undefined'&&easyReviewModel?String(easyReviewModel.text||'').replace(/^\s+|\s+$/g,''):'';
                if(rm)p.review_model=rm;else delete p.review_model;
                var rt=typeof easyReviewThinking!=='undefined'&&easyReviewThinking&&easyReviewThinking.selection?easyReviewThinkingModes[easyReviewThinking.selection.index]:'';
                if(rt)p.review_thinking=rt;else delete p.review_thinking;
            }
            p.group_size=prior.group_size||(mode===1&&!localOrHybrid?12:20);p.max_input_chars=prior.max_input_chars||64000;p.max_tokens=prior.max_tokens||8192;p.timeout=prior.timeout||90;p.retries=prior.retries===undefined?0:prior.retries;p.json_mode=true;p.context_segments=prior.context_segments===undefined?12:prior.context_segments;
            var picked=typeof easyThinking!=='undefined'&&easyThinking.selection?easyThinkingModes[easyThinking.selection.index]:'auto';
            var isAdaptiveHaiku=/(^|\/)claude-haiku-5-5$/i.test(p.model);
            var isReasoningModel=/(^|\/)(?:claude-|gemini-|gpt-5|o[134](?:$|-)|deepseek-(?:r|v4)|qwq|qwen3)/i.test(p.model);
            p.thinking=picked==='auto'?(isReasoningModel?'adaptive':'disabled'):picked;
            if(isAdaptiveHaiku&&p.thinking==='enabled')throw Error('Claude Haiku 5.5 cần Bật thích ứng ở mục Lý luận.');
            p.vision_mode=localOrHybrid?'off':(mode===2?'page':(mode===1?'target_crop':'off'));p.key_env=p.key_env||EASY_KEY_ENV;p.auto_accept=false;
            if(!p.series_memory && p.series_memory!==false && seriesName && typeof easyAutoMemory!=='undefined' && easyAutoMemory && easyAutoMemory.value===true && typeof File!=='undefined'){
                try{
                    var pf=new File(project), baseName=decodeURI(pf.name).replace(/\.json$/i,'')+'.memory.json';
                    var dirs=[['.',pf.parent],['..',pf.parent&&pf.parent.parent],['../..',pf.parent&&pf.parent.parent&&pf.parent.parent.parent]];
                    for(var di=0;di<dirs.length;di++){
                        var candDir=dirs[di][1];
                        if(candDir && (new File(candDir.fsName+'/series-memory.sqlite3')).exists && (new File(candDir.fsName+'/'+baseName)).exists){
                            var autoMem={binding:baseName,database:'series-memory.sqlite3',context_qa:true,allow_unverified_context:true};
                            if(dirs[di][0]!=='.')autoMem.series_root=dirs[di][0];
                            if(typeof featureReady==='function' && featureReady('alignment'))autoMem.story_mode='semantic';
                            else autoMem.story_mode='exact';
                            p.series_memory=autoMem;
                            break;
                        }
                    }
                }catch(_){}
            }
            return p;
        }
        // Resuming must keep the saved streaming settings and last clean engine.
        function savedStreamingSettings(projectFile,folder){
            if(!projectFile.exists)return null;
            var data=rpc({operation:'translation_load',project:projectFile.fsName});
            var run=data.runs.length?data.runs[data.runs.length-1]:null;
            if(!run || !run.streaming)return null;
            var profile=null,i;
            for(i=0;i<data.profiles.length;i++)if(data.profiles[i].revision===run.profile_revision)profile=data.profiles[i].values;
            if(!profile)throw Error('Không tìm thấy cấu hình gốc của lượt dịch đang tiếp tục.');
            if(data.profiles[data.profiles.length-1].revision!==run.profile_revision)
                profile=rpc({operation:'translation_stream_profile',project:projectFile.fsName});
            var log=latestDraftLog(folder,projectFile.fsName,run.id),engine=null;
            if(log){
                var pages=MJSON.parse(MTA.read(log)).pages||[];
                for(i=pages.length-1;i>=0;i--)if(pages[i].status==='draft' && pages[i].engine){engine=pages[i].engine;break;}
            }
            return {profile:profile,engine:engine};
        }
        // Reuse a project tied to this folder/output when a prior supervised
        // job proves the current fingerprint, or one unindexed large page was
        // renamed without changing any source metadata or page ordering.
        function recoverSupervisedProject(sourceFolder,out,files,currentKey){
            var direct=new File(out.fsName+'/project_'+currentKey+'.json');
            if(direct.exists)return {project:direct,rename:null};
            var runs=new Folder(root.fsName+'/work/supervised');if(!runs.exists)return {project:direct,rename:null};
            var dirs=runs.getFiles(function(f){return f instanceof Folder;}),matches={},count=0,result=null,related=false;
            var ordered=files.slice(0);ordered.sort(function(a,b){var aa=decodeURI(a.name).match(/\d+|\D+/g),bb=decodeURI(b.name).match(/\d+|\D+/g);for(var z=0;z<Math.min(aa.length,bb.length);z++){var av=/^\d+$/.test(aa[z])?Number(aa[z]):aa[z].toLowerCase(),bv=/^\d+$/.test(bb[z])?Number(bb[z]):bb[z].toLowerCase();if(av<bv)return -1;if(av>bv)return 1;}return aa.length-bb.length;});
            for(var i=0;i<dirs.length;i++){
                var jobFile=new File(dirs[i].fsName+'/job.json'),job;
                if(!jobFile.exists)continue;
                try{job=MJSON.parse(MTA.read(jobFile));}catch(_){continue;}
                if(job.folder!==sourceFolder.fsName || job.output!==out.fsName || !job.sourceKey || !job.project)continue;
                var project=new File(job.project);
                if(!project.exists || project.parent.fsName!==out.fsName || !/^project_[0-9a-f]{16}\.json$/i.test(project.name) || matches[project.fsName])continue;
                related=true;
                var rename=null,oldName=null,heavy=job.heavyPages||[];
                if(job.sourceKey!==currentKey){
                    for(var h=0;h<heavy.length;h++){
                        var found=MTA.sourceRenameCandidate(sourceFolder.fsName,files,heavy[h],job.sourceKey);
                        if(found){if(rename){rename=null;oldName=null;break;}rename=found;oldName=heavy[h];}
                    }
                    if(!rename)continue;
                }
                var data;
                try{data=rpc({operation:'translation_resume_inventory',project:project.fsName});}catch(loadError){if(loadError.workerUnresponsive)throw loadError;continue;}
                if(!data.streaming)continue;
                var valid=true;
                for(var p=0;p<data.pages.length;p++){
                    var page=data.pages[p],ordinal=page.ordinal;
                    if(ordinal<1 || ordinal>ordered.length || decodeURI(ordered[ordinal-1].name)!==page.page_id ||
                       (rename && (page.page_id===oldName || page.page_id===rename))){valid=false;break;}
                }
                if(valid && !matches[project.fsName]){matches[project.fsName]=true;count++;result={project:project,rename:rename?{from:oldName,to:rename}:null};}
            }
            if(count>1)throw Error('Có nhiều project cũ phù hợp; hãy chọn thư mục kết quả riêng để tránh ghép nhầm.');
            if(!count && related)throw Error('Ảnh hoặc thứ tự trang không còn khớp project trước; chưa thể tiếp tục an toàn. Khôi phục ảnh cũ hoặc chọn thư mục kết quả mới.');
            return result||{project:direct,rename:null};
        }
        function reconcileSupervisedSource(job,jobPath,folder,out){
            var files=MTA.volumeSourceFiles(folder,job.pageNames);
            var key=MTA.sourceProjectKey(folder.fsName,files);
            if(key===job.sourceKey)return {sourceKey:key,heavyPages:job.heavyPages||[]};
            var found=recoverSupervisedProject(folder,out,files,key);
            if(found.project.fsName!==job.project || !found.rename)throw Error('Ảnh đầu vào đã đổi; không xác minh được an toàn để tiếp tục. Các trang đã xuất vẫn được giữ.');
            var heavy=(job.heavyPages||[]).slice(0);
            for(var h=0;h<heavy.length;h++)if(heavy[h]===found.rename.from)heavy[h]=found.rename.to;
            if(MTA.sourceProjectKey(folder.fsName,MTA.volumeSourceFiles(folder,job.pageNames))!==key)
                throw Error('Ảnh đầu vào tiếp tục thay đổi trong khi kiểm tra; đã dừng an toàn.');
            job.sourceKey=key;job.heavyPages=heavy;
            job.sourceRename={from:found.rename.from,to:found.rename.to};
            MTA.writeCheckpoint(new File(jobPath),MJSON.stringify(job));
            return {sourceKey:key,heavyPages:heavy};
        }
        function syncEasyFolder(f){
            if(!easyFolder || !f || easyFolder.fsName!==f.fsName){easyPageNames=null;lastReportHtml=null;easyReport.enabled=false;}
            easyFolder=f;
            refreshEasyScope();
            if(f && (!easyName.text || easyName.text===easySuggestedName))easyName.text=decodeURI(f.name);
            easySuggestedName=f?decodeURI(f.name):'';
            selectSeriesByName(f?easyName.text:'');
        }
        function refreshEasyScope(){
            var total=easyFolder?MTA.volumeSourceFiles(easyFolder,null).length:0;
            var n=easyPageNames?easyPageNames.length:total;
            easyPickPages.enabled=!!easyFolder;
            var label=easyFolder?decodeURI(easyFolder.name):'';
            if(label.length>34)label=label.substr(0,31)+'…';
            easyFolderInfo.text=easyFolder?(easyPageNames?n+'/'+total+' trang':total+' trang')+' · '+label:'Chưa chọn thư mục';
            easyFolderInfo.helpTip=easyFolder?easyFolder.fsName:'';
            easyDirect.text=easyPageNames?'Chạy các trang đã chọn':'Chạy cả chương ngay';
            easyShowOut();
            if(easyFolder)easySay(n?'Đã chọn '+n+' trang. Bấm "Bắt đầu" khi sẵn sàng.':'Thư mục này không có ảnh JPG, PNG hoặc PSD.');
        }
        function chooseEasyPages(files,previous){
            var d=new Window('dialog','Chọn trang truyện');d.orientation='column';d.alignChildren='fill';
            d.add('statictext',undefined,'Giữ Shift để chọn một dải. Giữ ⌘ trên Mac hoặc Ctrl trên Windows để chọn trang rời.');
            var list=d.add('listbox',undefined,[],{multiselect:true});list.preferredSize=[545,365];
            var chosen={},selected=[],result=null;
            for(var i=0;previous && i<previous.length;i++)chosen['$'+previous[i]]=true;
            for(var j=0;j<files.length;j++){
                var name=decodeURI(files[j].name),item=list.add('item',name);
                if(chosen['$'+name])selected.push(item);
            }
            if(selected.length)list.selection=selected;
            var count=d.add('statictext',undefined,'');count.characters=38;
            var actions=d.add('group'),all=actions.add('button',undefined,'Dùng cả thư mục'),
                apply=actions.add('button',undefined,'Dùng trang đã chọn',{name:'ok'});
            actions.add('button',undefined,'Hủy',{name:'cancel'});
            list.onChange=function(){
                var n=list.selection?list.selection.length:0;
                count.text='Đã chọn '+n+'/'+files.length+' trang';apply.enabled=n>0;
            };list.onChange();
            all.onClick=function(){result={names:null};d.close(1);};
            apply.onClick=function(){
                var items=list.selection,names=[];
                for(var k=0;items && k<items.length;k++)names.push(decodeURI(files[items[k].index].name));
                if(names.length){result={names:names};d.close(1);}
            };
            return d.show()===1?result:null;
        }
        easyChoose.onClick=function(){
            var f=Folder.selectDialog('Chọn thư mục chứa ảnh truyện (JPG, PNG hoặc PSD)');if(!f)return;
            inputFolder=f;sourceInfo.text=f.fsName+' (dùng cho cả chương)';syncEasyFolder(f);
        };
        easyPickPages.onClick=function(){
            if(!easyFolder)return;
            try{
                var files=MTA.volumeSourceFiles(easyFolder,null);
                if(!files.length)throw Error('Thư mục không có ảnh JPG, PNG hoặc PSD.');
                var selection=chooseEasyPages(files,easyPageNames);
                if(selection){easyPageNames=selection.names;lastReportHtml=null;easyReport.enabled=false;refreshEasyScope();}
            }catch(e){alert(e.message);}
        };
        easyReport.onClick=function(){if(lastReportHtml){try{(new File(lastReportHtml)).execute();}catch(e){alert('Không mở được báo cáo: '+e.message);}}};
        easySavedDraft.onClick=function(){run(function(){
            if(!easyFolder)throw Error('Hãy chọn thư mục truyện và phạm vi trang trước.');
            var project=File.openDialog('Chọn project JSON chứa bản dịch đã lưu');
            if(!project)return;
            var state=rpc({operation:'translation_load',project:project.fsName});
            if(!state.runs.length)throw Error('Project chưa có lượt dịch đã lưu.');
            var runId=state.runs[state.runs.length-1].id, files=easyFiles(), drafts=[];
            function draftRpc(payload){
                payload.ui_version=MTA.uiVersion;
                payload.worker_scope=project.fsName;
                return MTA.request(root,payload,function(){return tick();},true);
            }
            var render=chapterRender(easyEngine());
            render.formats=easyKeepPsd.value?['pdf','psd']:['pdf'];
            render.pdfLayers=true;render.previewOnly=false;render.color=easyColor.selection.index;
            var base=easyOutput||project.parent;
            var output=MTA.mkdir(base.fsName+'/Ban nhap - can sua/'+MTA.unique());
            for(var i=0;i<files.length;i++){
                var file=files[i], page=decodeURI(file.name);
                if(!tick('Xuất nháp giữ layer '+page,100*i/files.length))break;
                try{
                    drafts.push(MTAChapterExport.savedDraft({project:project.fsName,run_id:runId,page_id:page,
                        input:file.fsName,draft_dir:output.fsName},render,draftRpc,function(){return tick();}));
                }catch(e){
                    if(cancelled || e.workerUnresponsive)break;
                    drafts.push({page:page,state:'attention',reason:String(e.message||e)});
                }
            }
            MTAChapterExport.writeDraftReport(output,drafts);
            easySay('Đã xử lý '+drafts.length+'/'+files.length+' trang. Báo cáo nằm ở '+output.fsName);
            alert('Mở BAO_CAO_NHAP.txt trong thư mục '+output.fsName+' để xem file và vùng phải rà.');
        });};
        var easyRunning=false, easyLastEnd=0, easyLastAction=null;
        function easyRun(action){
            if(!MTA.automaticClickAllowed(easyRunning,easyLastAction,easyLastEnd,action,(new Date()).getTime()))return;
            easyRunning=true;
            try{easyRunBody(action);}
            finally{easyRunning=false;easyLastAction=action;easyLastEnd=(new Date()).getTime();}
        }
        function easyRunBody(action){
            run(function(){
                var direct=action==='direct',sampleOnly=action==='sample';
                if(!easyFolder)throw Error('Hãy chọn thư mục truyện trước.');
                easySaveApi();
                var inputFiles=easyFiles(),count=inputFiles.length;if(!count)throw Error('Thư mục không có ảnh JPG, PNG hoặc PSD.');
                var sourceKey=MTA.sourceProjectKey(easyFolder.fsName,inputFiles);
                var destination=easyOutFolder(sourceKey);
                var projectFile=new File(destination.fsName+'/project_'+sourceKey+'.json');
                var mode=easyMode.selection?easyMode.selection.index:0;
                var selectedProfile=easyProfile(projectFile.fsName,mode);
                // Everything the run needs is checked first, so a missing dependency (Baberu OCR, models, key...)
                // is reported now with its fix, not hours into the run.
                if(!direct){
                    var chk=easyEnvCheck(selectedProfile);
                    if(chk.bad.length){easySay('Thiếu '+chk.bad.length+' mục bắt buộc; chưa chạy gì cả.');alert('Chưa chạy được vì còn thiếu (máy chưa làm gì cả):\n\n'+chk.bad.join('\n\n')+'\n\nSửa xong bấm "Kiểm tra môi trường" rồi chạy lại.');return;}
                }
                if(!aiDetector.value)throw Error('Chưa có model AI nhận diện bong bóng. Hãy cài model (xem hướng dẫn cài đặt) rồi mở lại script.');
                lang.selection=lang.find('jpn_vert');rtl.value=true;
                // Output: one Adobe Photoshop PDF per page that keeps every layer (the main file); PSD only if asked.
                savePdf.value=true;pdfLayers.value=(easyPdfKind.selection?easyPdfKind.selection.index:0)===0;savePsd.value=easyKeepPsd.value===true;colorMode.selection=easyColor.selection?easyColor.selection.index:0;
                // No saved font yet: use an installed comic font (Pangolin, then Itim) instead of the Arial default.
                if(!fontSettingsFile.exists){
                    var comic=chooseFontById(font,'Pangolin-Regular')?'Pangolin-Regular':(chooseFontById(font,'Itim-Regular')?'Itim-Regular':null);
                    if(comic){chooseFontById(boxFont,comic);chooseFontById(shoutFont,comic);}
                    else easySay('Chưa cài font comic (Pangolin hoặc Itim) nên chữ sẽ dùng '+font.selection.text+'. Cài font trong thư mục assets/fonts rồi mở lại script để đẹp hơn.');
                }
                var out=MTA.mkdir(destination.fsName);outputFolder=out;outInfo.text=out.fsName;
                var engine=easyEngine(),escalated=false,decision=null,trial=null;
                var pick=null;
                // 1) Preflight on three spread-out pages: weak cleaning escalates to the AI engine once; a hopeless run stops here.
                if(!direct){
                pick=rpc({operation:'translation_preflight_pick',count:count}).indices;
                for(var attempt=0;attempt<2;attempt++){
                    var sub=MTA.mkdir(out.fsName+'/chay_thu_'+(attempt===0?'1':'2_AI')+'/'+MTA.unique());
                    var pf=new File(sub.fsName+'/project.json');
                    var sampleProfile=MJSON.parse(MJSON.stringify(selectedProfile));
                    delete sampleProfile.series_memory;
                    trial=runVolume({project:pf.fsName,profile:sampleProfile,title:'Báo cáo chạy thử',note:easySay,label:'[Chạy thử '+(attempt+1)+'] ',engine:engine,folder:easyFolder,pageNames:easyPageNames,indices:pick,output:sub,openReport:false});
                    if(trial.aborted)throw Error(volumeAbortMessage(trial.abortReason));
                    decision=rpc({operation:'translation_preflight_decide',pages:trial.log,engine:engine.id,escalated:escalated});
                    if(trial.html)lastReportHtml=trial.html;
                    if(decision.action==='escalate'){
                        var next=easyEngineById(decision.next_engine);
                        if(next){easySay(decision.message);engine=next;escalated=true;continue;}
                        decision={action:'go',message:decision.message+' Engine AI chưa sẵn sàng nên tiếp tục bằng engine thường; nhiều bong bóng sẽ cần xử lý tay.'};
                    }
                    break;
                }
                easyReport.enabled=!!lastReportHtml;easySay(decision.message);
                if(decision.action==='stop'){alert('Chưa nên chạy toàn bộ trang đã chọn.\n\n'+decision.message+(lastReportHtml?'\n\nBáo cáo chạy thử có ở nút "Mở báo cáo gần nhất".':''));return;}
                if(sampleOnly){
                    var sampleMessage=decision.message.replace(/Bắt đầu chạy cả tập\.?/g,'Chạy thử đã kết thúc. Bấm "Bắt đầu" để chạy phạm vi đã chọn.');
                    easySay(sampleMessage);
                    alert('Đã chạy xong '+trial.log.length+' trang thử.\n\n'+sampleMessage);
                    if(lastReportHtml){try{(new File(lastReportHtml)).execute();}catch(_){}}return;
                }
                }
                // 2) The whole volume, unattended.
                if(MTA.sourceProjectKey(easyFolder.fsName,easyFiles())!==sourceKey)throw Error('Danh sách hoặc nội dung ảnh đầu vào đã thay đổi trong khi chạy thử. Hãy chạy lại với bộ ảnh ổn định.');
                easySay((direct?'Bắt đầu trực tiếp. ':'Đã xong chạy thử. ')+'Đang nhận diện và đọc chữ toàn bộ '+count+' trang; bước này có thể mất thời gian.');
                var res=runStreamingVolume({project:projectFile.fsName,profile:selectedProfile,title:'Báo cáo: '+(easyName.text||'bộ truyện'),note:easySay,label:'',engine:engine,folder:easyFolder,pageNames:easyPageNames,output:out,sourceKey:sourceKey});
                if(res.html){lastReportHtml=res.html;easyReport.enabled=true;}
                var sm=res.summary||{ok:0,look:0,fix:0,pages:0};
                var done='ĐÃ XỬ LÝ '+sm.pages+' trang: '+sm.ok+' trang ổn, '+sm.look+' nên xem lại, '+sm.fix+' cần sửa.';
                easySay(done+(res.html?' Báo cáo chi tiết đã mở trong trình duyệt.':' Chi tiết nằm trong log kết quả.'));
                alert(done+'\n\n'+(res.html?'Báo cáo đã mở trong trình duyệt. ':'Log kết quả: '+(res.logFile?res.logFile.fsName:'chưa có')+'. ')+'File Photoshop PDF nằm trong:\n'+out.fsName);
                if(sm.fix+sm.look>0&&confirm('Mở rà soát nhanh ngay bây giờ?\n(Bạn cũng có thể mở sau bằng nút "3. Rà soát nhanh trong Photoshop".)'))openReview(projectFile.fsName,out);
            });
        }
        easyReview.onClick=function(){try{
            if(!easyFolder)throw Error('Hãy chọn thư mục truyện trước.');
            var key=MTA.sourceProjectKey(easyFolder.fsName,easyFiles()),folder=easyOutFolder(key);
            openReview((new File(folder.fsName+'/project_'+key+'.json')).fsName,folder);
        }catch(e){alert('Không mở được rà soát: '+(e.message||e));}};
        easyFeedbackImport.onClick=function(){try{
            var opts={};
            if(easyFolder){
                try{var key=MTA.sourceProjectKey(easyFolder.fsName,easyFiles()),folder=easyOutFolder(key);opts.project=(new File(folder.fsName+'/project_'+key+'.json')).fsName;opts.sidecarFolder=folder;}catch(_){}
            }
            openFeedbackImporter(opts);
        }catch(e){alert('Không mở được đối soát sửa tay: '+(e.message||e));}};
        easyStart.onClick=function(){easyRun('preflight');};
        easyTry.onClick=function(){easyRun('sample');};
        easyDirect.onClick=function(){easyRun('direct');};
        easySupervised.onClick=function(){
            try{
                if(!/mac/i.test($.os))throw Error('Chế độ tự phục hồi hiện chỉ hỗ trợ macOS.');
                if(app.documents.length)throw Error('Hãy lưu và đóng mọi tài liệu Photoshop trước khi chạy có giám sát.');
                if(!easyFolder)throw Error('Hãy chọn thư mục truyện trước.');
                easySaveApi();
                if(!aiDetector.value)throw Error('Thiếu model AI nhận diện bong bóng.');
                var inputFiles=easyFiles();if(!inputFiles.length)throw Error('Thư mục không có ảnh.');
                var sourceKey=MTA.sourceProjectKey(easyFolder.fsName,inputFiles);
                var paths=[],heavyPages=[],colorIndex=easyColor.selection?easyColor.selection.index:0;
                for(var hi=0;hi<inputFiles.length;hi++)paths.push(inputFiles[hi].fsName);
                try{
                    easySay('Đang kiểm tra kích thước ảnh để tách trang lớn…');
                    var inspected=rpc({operation:'inspect_input_memory',paths:paths,requested_channels:colorIndex===2?4:(colorIndex===1?3:0)}).items;
                    if(!inspected || inspected.length!==inputFiles.length)throw Error('Không đủ thông tin kích thước ảnh.');
                    for(hi=0;hi<inputFiles.length;hi++)if(inspected[hi].heavy)heavyPages.push(decodeURI(inputFiles[hi].name));
                }catch(probeError){
                    if(probeError.workerUnresponsive)throw probeError;
                    // If header inspection is unavailable, process each page
                    // alone rather than making an unbounded assumption.
                    for(hi=0;hi<inputFiles.length;hi++)heavyPages.push(decodeURI(inputFiles[hi].name));
                }
                if(MTA.sourceProjectKey(easyFolder.fsName,easyFiles())!==sourceKey)throw Error('Ảnh đầu vào đã đổi trong khi kiểm tra kích thước; hãy bắt đầu lại.');
                var out=MTA.mkdir(easyOutFolder(sourceKey).fsName);
                var recovered=recoverSupervisedProject(easyFolder,out,inputFiles,sourceKey),project=recovered.project;
                var resume=savedStreamingSettings(project,out),engine=null;
                if(resume && resume.engine){
                    engine=easyEngineById(resume.engine.id);
                    if(!engine || engine.version!==resume.engine.version)throw Error('Engine của lượt trước không sẵn sàng hoặc đã đổi phiên bản: '+resume.engine.id+' '+resume.engine.version);
                }else engine=easyEngine();
                var scanEngine=selectedEngine(),mode=easyMode.selection?easyMode.selection.index:0;
                var profile=resume?resume.profile:easyProfile(project.fsName,mode);
                if(!fontSettingsFile.exists){
                    var comic=chooseFontById(font,'Pangolin-Regular')?'Pangolin-Regular':(chooseFontById(font,'Itim-Regular')?'Itim-Regular':null);
                    if(comic){chooseFontById(boxFont,comic);chooseFontById(shoutFont,comic);}
                }
                options();
                var dir=MTA.mkdir(root.fsName+'/work/supervised/'+MTA.unique());
                app.system('/bin/chmod 700 '+MTA.shell(dir.fsName));
                var job={schema:1,script:(new File(root.fsName+'/Photoshop_Typeset.jsx')).fsName,
                    folder:easyFolder.fsName,output:out.fsName,project:project.fsName,sourceKey:sourceKey,pageNames:easyPageNames,
                    profile:profile,title:'Báo cáo: '+(profile.series_name||easyName.text||'bộ truyện'),engine:engine,scanEngine:scanEngine,
                    cancel:dir.fsName+'/cancel',progress:dir.fsName+'/progress.json',heavyPages:heavyPages,settings:{pdfLayers:(easyPdfKind.selection?easyPdfKind.selection.index:0)===0,
                    psd:easyKeepPsd.value===true,color:easyColor.selection?easyColor.selection.index:0,png:png.value,jpg:jpg.value,
                    dialogue:fontIds[font.selection.index],box:fontIds[boxFont.selection.index],shout:fontIds[shoutFont.selection.index],
                    automatic:autoRoles.value,uppercase:uppercaseText.value,autoSize:autoSize.value,multiLobe:multiLobe.value===true,sizePolicy:options().sizePolicy,standardSize:standardSize.text,min:minSize.text,max:maxSize.text,
                    styleProfile:selectedStyleProfile()?MTAStyles.copy(selectedStyleProfile()):null,
                    autoLeading:leadingAuto.value,leading:leading.text,detail:detailChoice.selection.index,hardware:hwChoice.selection.index,
                    magi:magiOrder.value,koharu:koharuOrder.value,alreadyClean:alreadyClean.value}};
                var jobFile=new File(dir.fsName+'/job.json');MTA.write(jobFile,MJSON.stringify(job));
                var stopFile=new File(dir.fsName+'/Dung.command');
                MTA.write(stopFile,'#!/bin/sh\ntouch '+MTA.shell(job.cancel)+'\n');
                app.system('/bin/chmod 700 '+MTA.shell(stopFile.fsName));
                var retryFile=new File(dir.fsName+'/Tiep_tuc.command');
                MTA.write(retryFile,'#!/bin/sh\ntouch '+MTA.shell(dir.fsName+'/resume')+'\n');
                app.system('/bin/chmod 700 '+MTA.shell(retryFile.fsName));
                var python=new File(root.fsName+'/.venv/bin/python');if(!python.exists)throw Error('Thiếu Python trong .venv.');
                var keepAwake=(new File('/usr/bin/caffeinate')).exists?'/usr/bin/caffeinate -di ':'';
                var command='cd '+MTA.shell(root.fsName)+' && '+keepAwake+MTA.shell(python.fsName)+' -m manga_ai.photoshop_supervisor '+MTA.shell(jobFile.fsName)+' > '+MTA.shell(dir.fsName+'/supervisor.log')+' 2>&1 &';
                alert('Sẽ khởi động bộ giám sát khi bạn đóng thông báo. Photoshop sẽ chạy theo từng nhóm và tự mở lại khi cần.'+
                    (resume?'\n\nTiếp tục project cũ với cấu hình đã lưu: '+profile.model+', chế độ ảnh '+profile.vision_mode+', engine '+engine.id+'.':'')+
                    (recovered.rename?'\nNhận diện ảnh chưa xử lý đã đổi tên: '+recovered.rename.from+' → '+recovered.rename.to+'.':'')+
                    '\nTrang lớn hoặc chưa đọc được kích thước sẽ được xử lý riêng: '+heavyPages.length+'.'+
                    '\n\nTrạng thái: '+dir.fsName+'/supervisor_status.json\nTiến độ: '+dir.fsName+'/progress.json\nMở Dung.command để dừng an toàn; khi API lỗi xác thực, sửa key hoặc quyền rồi mở Tiep_tuc.command để thử lại.');
                app.system('/bin/sh -c '+MTA.shell(command));
                supervisorStarting=dir;
                win.close();
            }catch(e){alert('Không bắt đầu được chế độ giám sát: '+String(e.message||e));}
        };
        loadEngines();easyFillEngines();easyRefreshKey();
        try{easyRenderPlan(rpc({operation:'translation_env_check',key_env:EASY_KEY_ENV}));}catch(_){easyPlan.text='Chưa kiểm tra được môi trường. Bấm "Kiểm tra môi trường".';}
        if(supervisedPath){
            (function(){
                var response;
                try{
                    if(cancelled || (new File(supervisedJob.cancel)).exists){cancelled=true;throw Error('Đã hủy trước khi bắt đầu.');}
                    if(app.documents.length && !supervisedJob.allowOpenDocs)throw Error('Photoshop có tài liệu đang mở; dừng để bảo vệ tài liệu.');
                    // The first attempt may attach to an already-running
                    // Photoshop. Clear cache before opening its first page too.
                    try{app.purge(PurgeTarget.ALLCACHES);}catch(_){} try{$.gc();}catch(_){}
                    var st=supervisedJob.settings;
                    supervisedStyleProfile=st.styleProfile?MTAStyles.profile(st.styleProfile):null;
                    if(!chooseFontById(font,st.dialogue)||!chooseFontById(boxFont,st.box)||!chooseFontById(shoutFont,st.shout))throw Error('Thiếu font đã dùng cho lượt chạy.');
                    autoRoles.value=st.automatic;uppercaseText.value=st.uppercase;autoSize.value=st.autoSize;sizePolicy.selection={adaptive:0,uniform:1,fixed:2}[st.sizePolicy||'adaptive'];standardSize.text=String(st.standardSize||18);
                    multiLobe.value=st.multiLobe===true;
                    minSize.text=st.min;maxSize.text=st.max;leadingAuto.value=st.autoLeading;leading.text=st.leading;
                    detailChoice.selection=st.detail;hwChoice.selection=st.hardware;magiOrder.value=st.magi;koharuOrder.value=st.koharu;
                    alreadyClean.value=st.alreadyClean;lang.selection=lang.find('jpn_vert');rtl.value=true;
                    savePdf.value=true;pdfLayers.value=st.pdfLayers;savePsd.value=st.psd;colorMode.selection=st.color;png.value=st.png;jpg.value=st.jpg;
                    selectSavedEngine(supervisedJob.scanEngine);
                    if(!easyEngineById(supervisedJob.engine.id) || easyEngineById(supervisedJob.engine.id).version!==supervisedJob.engine.version)throw Error('Engine clean đã lưu không sẵn sàng hoặc đã đổi phiên bản.');
                    if(!aiDetector.value)throw Error('Thiếu model AI nhận diện.');
                    var folder=new Folder(supervisedJob.folder),out=new Folder(supervisedJob.output);
                    if(!folder.exists || !out.exists)throw Error('Thư mục ảnh hoặc kết quả không còn sẵn sàng.');
                    reconcileSupervisedSource(supervisedJob,supervisedPath,folder,out);
                    busy=true;for(var ci=0;ci<controls.length;ci++)controls[ci].enabled=false;close.enabled=false;
                    var res=runStreamingVolume({project:supervisedJob.project,profile:supervisedJob.profile,title:supervisedJob.title,
                        note:easySay,engine:supervisedJob.engine,folder:folder,pageNames:supervisedJob.pageNames,output:out,sourceKey:supervisedJob.sourceKey,
                        startIndex:supervisedCursor,batchSize:supervisedBatchSize,pressureFile:supervisedPressure,heavyPages:supervisedJob.heavyPages||[],resumeSavedProfile:true,
                        reconcileSource:function(){return reconcileSupervisedSource(supervisedJob,supervisedPath,folder,out);},maxBatches:supervisedMaxBatches,openFinalReport:false});
                    response=res.recycle?{state:'recycle',next_cursor:res.nextStart}:{state:res.pendingPages.length?'needs_attention':'complete',
                        message:res.pendingPages.length?'Còn '+res.pendingPages.length+' trang chưa hoàn tất; xem báo cáo và chạy lại để tiếp tục.':'Đã chạy hết các nhóm. Xem báo cáo trong '+out.fsName,
                        pending_pages:res.pendingPages,summary:res.summary,report:res.html};
                }catch(se){response={state:cancelled?'cancelled':'failed',message:String(se.message||se)+(se.line?' (dòng '+se.line+')':'')};}
                try{MTA.write(new File(supervisedResult),MJSON.stringify(response));}catch(_){}
                busy=false;
            })();
        }else{
            syncInputs();win.center();win.show();
            if(supervisorStarting)MTA.write(new File(supervisorStarting.fsName+'/ready'),'ready');
        }
    } catch (e) {
        if(supervisedResult){try{MTA.write(new File(supervisedResult),MJSON.stringify({state:cancelled?'cancelled':'failed',message:String(e.message||e)+(e.line?' (dòng '+e.line+')':'')}));}catch(_){}}
        else alert('Manga Typesetter AI: ' + e.message + (e.line ? '\nDòng: ' + e.line : ''));
    }
    finally {
        app.preferences.rulerUnits = oldRuler; app.preferences.typeUnits = oldType; app.displayDialogs = oldDialogs;
    }
})();
