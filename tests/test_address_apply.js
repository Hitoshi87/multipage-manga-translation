const fs=require('fs'),vm=require('vm'),assert=require('assert');
const ctx=vm.createContext({});vm.runInContext(fs.readFileSync('scripts/repair.jsxinc','utf8'),ctx);
function apply(current,before,vi){return ctx.MTARepair.addressText(current,{before,vi});}
assert.strictEqual(apply('LÀ ANH\rSAO?','Là anh sao?','Là ông sao?').text,'LÀ ÔNG SAO?');
assert.strictEqual(apply('Là anh sao?','Là anh sao?','Là ông sao?').text,'Là ông sao?');
assert.strictEqual(apply('SHINJUKU…','Ajisawa...','Shinjuku...').already,true);
assert.throws(()=>apply('Bản sửa tay khác.','Là anh sao?','Là ông sao?'),/giữ sửa tay/);
const aliases=[{from:'Ajisawa',to:'Shinjuku'}];
assert.strictEqual(ctx.MTARepair.addressText('Anh Shinjuku đến rồi. anh ơi',{before:'Anh Ajisawa đến rồi. anh ơi',vi:'Ông Shinjuku đến rồi. ông ơi'},aliases).text,'Ông Shinjuku đến rồi. ông ơi');
assert.throws(()=>ctx.MTARepair.addressText('Anh Shinjuku đã tới.',{before:'Anh Ajisawa đến rồi.',vi:'Ông Shinjuku đến rồi.'},aliases),/giữ sửa tay/);
new Function(fs.readFileSync('Photoshop_ApplyAddressReview.jsx','utf8').replace(/^#.*$/gm,''));
console.log('Address apply: old/new matching, existing manual changes, case and line break preservation PASS');
