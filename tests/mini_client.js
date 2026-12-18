// 用 Node 模拟微信事件，访问测试脚本创建的临时后端，不连接开发者或生产环境。
const assert = require('node:assert/strict');
const { randomUUID } = require('node:crypto');
const url = process.argv[2];
assert.match(url, /^http:\/\/127\.0\.0\.1:\d+$/);
let app, page, navigation, lastRequest, notice;
global.App = config => { app = config; };
global.getApp = () => app;
global.Page = config => {
  page = config;
  page.setData = fields => {
    for (const [path, value] of Object.entries(fields)) {
      const parts = path.split('.');
      const target = parts.slice(0,-1).reduce((obj,k) => obj[k], page.data);
      target[parts.at(-1)] = value;
    }
  };
};
global.wx = {
  request(opts) {
    const method = opts.method || 'GET';
    const query = method === 'GET' ? '?' + new URLSearchParams(opts.data) : '';
    const body = method === 'GET' ? undefined : JSON.stringify(opts.data);
    lastRequest = fetch(opts.url + query, {method, headers: opts.header, body})
      .then(async r => opts.success({statusCode:r.status, data:await r.json(), header:Object.fromEntries(r.headers)}))
      .catch(opts.fail);
  },
  showModal(opts) { notice = opts.title; if (opts.success) opts.success({confirm:true}); },
  navigateTo(opts) { navigation = opts.url; },
  setNavigationBarTitle() {}, showToast() {}, pageScrollTo() {}
};
require('../miniprogram/app.js');
app.globalData.baseUrl = url;
require('../miniprogram/pages/records/records.js');
const event = dataset => ({currentTarget:{dataset}});
async function main() {
  await page.onShow();
  assert.ok(app.globalData.sessionToken);
  assert.equal(page.data.unlocked,false);
  const user = {name:randomUUID(), password:randomUUID()};
  page.setData(user);
  await page.auth(event({action:'create'}));
  assert.equal(page.data.unlocked,true);
  assert.equal(page.data.password,'');
  for (const [day,value] of [['2024-01-01','35'],['2024-05-01','28']]) {
    page.setData({day,report:'ALT '+value+' U/L 7-40'});
    await page.preview();
    assert.equal(page.data.pending[0].value,value);
    assert.equal(page.data.confirmed,false);
    page.confirm({detail:{value:['ok']}});
    await page.save();
  }
  assert.equal(page.data.records.length,2);
  assert.match(page.data.change,/-7 U\/L/);
  page.select(event({index:0}));
  page.select(event({index:1}));
  await page.sendDraft();
  assert.ok(navigation.endsWith('mode=agent'));
  const old = page;
  require('../miniprogram/pages/chat/chat.js');
  page.onLoad({mode:'agent'});
  assert.ok(page.data.formData.question.includes('35 U/L'));
  assert.equal(page.data.messages.length,0);
  page.setData({'formData.question':'HbA1c'});
  await page.lookupKnowledge();
  assert.match(page.data.matches[0].question,/糖化/);
  const chat = page;
  page = old;
  await page.auth(event({action:'lock'}));
  page = chat;
  page.onShow();
  assert.deepEqual(page.data.formData, {});
  assert.deepEqual(page.data.matches, []);
  page = old;
  assert.equal(page.data.records.length,0);
  page.setData(user);
  await page.auth(event({action:'unlock'}));
  assert.equal(page.data.records.length,2);
  await page.erase(event({index:0}));
  assert.equal(page.data.records.length,1);
  require('../miniprogram/pages/health/health.js');
  page.setData({'healthData.basic.age': '30', 'healthData.basic.genderIndex': 0});
  page.generateReport();
  await lastRequest;
  assert.equal(notice, '未生成报告');
  assert.equal(page.data.isGenerating, false);
  assert.deepEqual(page.data.reportHistory, []);
  page.resetConsultation();
  page.switchToChat();
  page.setData({healthHistory:[
    {date:'2025-04-03',values:[{type:'sleepDuration',value:'5.5',unit:'小时'},{type:'weight',value:62,unit:'kg'}]},
    {date:'2025-04-02',values:[{type:'sleepDuration',value:'6',unit:'小时'}]}
  ]});
  const ask = async value => {
    page.onChatInput({detail:{value}});
    await page.sendChatMessage();
    return page.data.chatMessages.at(-1);
  };
  const first = await ask('上课总犯困怎么办？');
  assert.deepEqual(first.facts,[]);
  assert.match(first.references[0].question,/白天经常犯困/);
  assert.match(page.data.promptHint,/睡着/);
  await page.openPersonal();
  assert.equal(page.data.profileOpen,true);
  page.setData({noteKind:1,noteText:'晚上九点喝咖啡'});
  await page.saveNote(event({}));
  assert.equal(page.data.notes.length,1);
  page.setData({noteKind:8,noteText:'睡眠日记',optIn:true});
  await page.saveNote(event({}));
  assert.ok(page.data.notes[0].dueEpoch);
  await page.saveNote(event({index:0,method:'PATCH',action:'cancel'}));
  assert.equal(page.data.notes[0].due,'');
  const api = require('../miniprogram/utils/api.js');
  const plan = page.data.notes[0];
  await api.request({url:'/api/personal/memory/'+plan.id, method:'PATCH',
    data:{cycle:plan.cycle,action:'schedule',confirmed:true,schedule:{consent:true,afterDays:0}}});
  await page.openPersonal();
  await page.openPersonal();
  assert.equal(page.data.pendingCount,1);
  page.beginReview(event({index:0}));
  page.selectReview({detail:{value:1}});
  page.typeReview({detail:{value:'白天精神更好'}});
  await page.saveNote(event({index:0,method:'PATCH',action:'review'}));
  assert.equal(page.data.notes[0].reviews[0].outcome,'better');
  assert.equal(page.data.pendingCount,0);
  page.setScope({detail:{value:['habit']}});
  page.setPhone({detail:{value:'sleepDuration'}});
  await page.openPersonal();
  const answer = await ask('上课很困');
  assert.match(answer.facts.join(' '),/5.75 小时/);
  assert.match(answer.facts.join(' '),/咖啡/);
  assert.doesNotMatch(answer.facts.join(' '),/体重/);
  const sid = page.data.personalId;
  assert.ok(sid);
  assert.match((await ask('已经有两周了')).facts.join(' '),/5.75 小时/);
  assert.equal(page.data.personalId,sid);
  await page.openPersonal();
  page.chooseMode({detail:{value:2}});
  page.setLearn({detail:{value:true}});
  page.setFollow({detail:{value:true}});
  await page.saveMode();
  assert.equal(page.data.assistantMode,'local');
  assert.match((await ask('我想制订运动计划')).content,/采纳后/);
  assert.match((await ask('好')).content,/已保存行动计划/);
  assert.match((await ask('运动打卡')).content,/已打卡/);
  page.onHide();
  assert.equal(page.data.personalId,'');
  assert.deepEqual(page.data.personalScope,[]);
  assert.equal(page.data.phoneType,'');
  assert.equal(page.data.promptHint,'');
  assert.doesNotMatch(JSON.stringify(page.data.chatMessages),/咖啡/);
  await lastRequest;
  console.log('私人咨询的按需授权、手机历史数值、追问、加密记忆和离开清理通过');
  console.log('小程序模拟事件、真实 Flask 后端、录入和锁定、对比预填、检索、删除、失败不写报告均通过');
}
main().catch(err => { console.error(err.message); process.exitCode = 1; });
