#target photoshop
#include "scripts/json.jsxinc"
#include "scripts/lettering_styles.jsxinc"
#include "scripts/core.jsxinc"
#include "scripts/repair.jsxinc"
/* Apply accepted address changes to copies of existing editable PDF/PSD pages. */
(function(){
    var file=File.openDialog('Chọn apply_address_job.json đã chuẩn bị','*.json');if(!file)return;
    var job=MJSON.parse(MTA.read(file));
    if(!job.id||!job.source||!job.output||!job.pages)throw Error('Job sửa xưng hô không hợp lệ.');
    var d=new Window('palette','Áp dụng xưng hô — lưu bản sao');d.orientation='column';d.alignChildren='fill';
    var message=d.add('statictext',undefined,'Đang chuẩn bị…');message.characters=90;
    var stop=d.add('button',undefined,'Dừng sau trang hiện tại'),cancelled=false;
    stop.onClick=function(){cancelled=true;message.text='Đang dừng tại checkpoint…';};d.onClose=function(){cancelled=true;return false;};d.show();
    try{
        var result=MTARepair.runAddress(job,function(text){message.text=text;d.update();return !cancelled;});
        var done=0,attention=0,fixed=0,already=0;
        for(var i=0;i<result.log.pages.length;i++){var row=result.log.pages[i];if(row.status==='complete')done++;else attention++;fixed+=row.fixed||0;already+=row.already||0;}
        d.onClose=null;d.close();
        alert((result.log.cancelled?'Đã dừng. ':'')+'Đã xuất '+done+' trang; cần xem lại '+attention+' trang.\nSửa '+fixed+' câu; '+already+' câu đã đúng sẵn.\nKết quả: '+result.folder.fsName+'\nChi tiết: repair_log.json.');
    }catch(e){d.onClose=null;d.close();alert('Không áp dụng được: '+String(e.message||e));}
})();
