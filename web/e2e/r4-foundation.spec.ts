/** Actual HTTP+database. Live-map mode is explicit; manually supplied costs are always test declarations. */
import { test, expect } from '@playwright/test'
import { randomUUID } from 'node:crypto'
import { mkdirSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
const api=process.env.VOYAURA_E2E_API_URL!, token=process.env.VOYAURA_E2E_TOKEN!
const headers={Authorization:`Bearer ${token}`}, live=process.env.VOYAURA_E2E_R4_REAL==='1'
const folder=process.env.VOYAURA_E2E_R4_FOLDER ?? '../.local/r4-browser-shots'
mkdirSync(folder,{recursive:true})

test(`R4 ${live?'真实高德':'明确人工测试地点'}：分项费用→闭馆/超预算→修正→确认→正式行程/刷新`,async({page,request},info)=>{
 test.setTimeout(150000)
 const errors:string[]=[];page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>d.accept())
 const beforeStats=(await(await request.get(`${api}/map/overview`,{headers})).json()).stats
 const selected:Array<{id:string;name:string}>=[]
 if(live) for(const name of ['越秀公园','中山纪念堂']){
  const res=await request.post(`${api}/agent/attractions/search`,{headers,data:{keywords:name,city_adcode:'440100',page:1,page_size:6}})
  expect(res.ok()).toBeTruthy()
  const found=(await res.json()).items.find((p:{name:string})=>p.name===name)
  expect(found,`真实搜索应返回${name}`).toBeTruthy();selected.push({id:found.id,name:found.name})
 }
 const start=new Date(Date.now()+7*86400000).toISOString().slice(0,10)
 const result=await request.post(`${api}/agent/runs`,{headers,data:{client_request_id:randomUUID(),kind:'plan',goal:'[R4软件验收输入] 预算日期核对，不代表实际到访或票务预订',city_adcode:'440100',city_name:'广州市',start_date:start,days:1,daily_start:'09:00',daily_end:'22:00',budget_yuan:500,transport:'walking',pace:'relaxed',interests:[],must_visit:live?selected.map(p=>p.name):[],selected_pois:selected,allow_external:live,allow_model:false,candidates:live?[]:[{name:'[R4测试]馆一',longitude:113.3,latitude:23.1,stay_minutes:60},{name:'[R4测试]馆二',longitude:113.301,latitude:23.101,stay_minutes:60}]}})
 expect(result.status()).toBe(201)
 let run=await result.json()
 if(live){
  const ids=new Set(selected.map(p=>`amap:${p.id}`))
  const patch=await request.patch(`${api}/agent/runs/${run.id}/draft`,{headers,data:{expected_revision:run.revision,activities:run.result.days.flatMap((d:{stops:Array<{candidate_id:string;stay_minutes:number}>})=>d.stops.filter(s=>ids.has(s.candidate_id)).map(s=>({candidate_id:s.candidate_id,day:1,stay_minutes:60})))}})
  expect(patch.ok()).toBeTruthy();run=await patch.json()
  const refreshed=await request.post(`${api}/agent/runs/${run.id}/routes/refresh`,{headers,data:{expected_revision:run.revision,allow_external:true}})
  expect(refreshed.ok()).toBeTruthy();run=await refreshed.json()
 }
 const original=run,baseRevision=run.revision
 expect(run.result.days[0].stops.length).toBe(2)
 if(live){expect(run.result.days[0].stops.every((s:{source:string})=>s.source==='amap')).toBeTruthy();expect(run.result.days[0].legs.length).toBeGreaterThan(0);expect(run.result.days[0].legs.every((l:{source:string;queried_at:string;duration_minutes:number})=>l.source==='amap'&&l.queried_at&&l.duration_minutes>0)).toBeTruthy()}
 await page.addInitScript(value=>{sessionStorage.setItem('voyaura.access-token',value);sessionStorage.setItem('voyaura.owner','AuroraRovella')},token)
 await page.goto(`/plan?run=${run.id}`)
 const panel=page.getByRole('region',{name:'费用与日期核对'})
 await expect(panel).toContainText('未知项未按免费计算')
 await panel.getByText('补充费用与日期信息',{exact:true}).click()
 await panel.getByLabel('核算同行人数',{exact:true}).fill('2')
 await panel.getByLabel('核算全程预算',{exact:true}).fill('100')
 await panel.getByRole('button',{name:'添加费用',exact:true}).click()
 await panel.getByLabel('费用类别1',{exact:true}).selectOption('meals')
 await panel.getByLabel('费用名称1',{exact:true}).fill('[验收输入]餐食估计')
 await panel.getByLabel('费用单价1',{exact:true}).fill('80')
 await panel.getByLabel('再乘同行人数',{exact:true}).check()
 await panel.getByLabel('每人票价1',{exact:true}).fill('20')
 await panel.getByLabel('每人票价2',{exact:true}).fill('0')
 await panel.getByLabel('闭馆1',{exact:true}).check()
 await panel.getByRole('button',{name:'应用费用与日期核对',exact:true}).click()
 await expect(panel).toContainText('已知费用已超预算')
 await expect(page.locator('.revision-label')).toContainText(String(baseRevision+1))
 let fetched=await(await request.get(`${api}/agent/runs/${run.id}`,{headers})).json()
 expect(fetched.result.verification_status).toBe('conflict')
 expect(fetched.result.validation.costs.known_total_yuan).toBe(200)
 expect((await request.post(`${api}/agent/runs/${run.id}/confirmation`,{headers,data:{expected_revision:fetched.revision}})).status()).toBe(409)
 await panel.scrollIntoViewIfNeeded();await page.screenshot({path:resolve(folder,`conflict-${info.project.name}.png`),fullPage:true})
 // Watch revision reset the draft fields, then explicitly reopen the disclosure.
 const details=panel.locator('details').filter({has:page.getByText('补充费用与日期信息',{exact:true})})
 if(!(await details.evaluate(el=>(el as HTMLDetailsElement).open))) await details.locator('summary').click()
 await panel.getByLabel('核算全程预算',{exact:true}).fill('800')
 await panel.getByLabel('闭馆1',{exact:true}).uncheck()
 await panel.getByLabel('预约状态1',{exact:true}).selectOption('not_required')
 await panel.getByLabel('预约状态2',{exact:true}).selectOption('not_required')
 const first=panel.locator('.venue-rule').first()
 await first.getByRole('button',{name:'添加开放时段',exact:true}).click()
 await panel.getByLabel('开放开始1-1',{exact:true}).fill('09:00');await panel.getByLabel('开放结束1-1',{exact:true}).fill('12:00')
 await first.getByRole('button',{name:'添加开放时段',exact:true}).click()
 await panel.getByLabel('开放开始1-2',{exact:true}).fill('14:00');await panel.getByLabel('开放结束1-2',{exact:true}).fill('21:00')
 await panel.getByLabel('核对备注1',{exact:true}).fill('[软件测试声明]非官方实时数据')
 for(const label of ['市内交通','住宿','往返交通']) await panel.locator('.not-applicable').getByLabel(label,{exact:true}).check()
 await panel.getByRole('button',{name:'应用费用与日期核对',exact:true}).click()
 await expect(page.locator('.revision-label')).toContainText(String(baseRevision+2))
 await expect(panel).toContainText('按已填费用计算未超预算')
 await page.getByRole('button',{name:'核对并保存当前草案',exact:true}).click()
 // Editing any un-applied figure invalidates the visible confirmation immediately.
 await panel.getByLabel('核算全程预算',{exact:true}).fill('801')
 await expect(page.locator('.confirmation-card')).toHaveCount(0)
 await panel.getByRole('button',{name:'应用费用与日期核对',exact:true}).click()
 await expect(page.locator('.revision-label')).toContainText(String(baseRevision+3))
 await page.getByRole('button',{name:'核对并保存当前草案',exact:true}).click()
 await page.locator('.confirmation-card input[type=checkbox]').check()
 await page.getByRole('button',{name:'确认保存到私人档案',exact:true}).click()
 await expect(page.locator('.saved-card')).toContainText('行程第1版')
 run=await(await request.get(`${api}/agent/runs/${run.id}`,{headers})).json()
 const trip=await(await request.get(`${api}/trips/${run.saved_trip_id}`,{headers})).json()
 expect(trip.requirements_snapshot.party_size).toBe(2)
 expect(trip.requirements_snapshot.expenses[0].unit_amount_yuan).toBe('80')
 expect(trip.requirements_snapshot.venue_rules[0].intervals.length).toBe(2)
 await page.reload();await expect(panel.locator('form')).toHaveCount(0)
 await expect(panel).toContainText('已知 ¥200')
 await panel.scrollIntoViewIfNeeded();await page.screenshot({path:resolve(folder,`saved-${info.project.name}.png`),fullPage:true})
 const overview=await(await request.get(`${api}/map/overview`,{headers})).json()
 expect(overview.stats).toEqual(beforeStats)
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBeTruthy()
 // Additional actual layout checks preserve business semantics at narrow width and larger text.
 if(info.project.name==='desktop'){
  for(const width of [320,768,1280,1920]){await page.setViewportSize({width,height:1000});expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBeTruthy()}
  await page.setViewportSize({width:1440,height:1000});await page.evaluate(()=>{const sizes=[...document.querySelectorAll<HTMLElement>('body *')].filter(el=>el instanceof HTMLElement).map(el=>[el,parseFloat(getComputedStyle(el).fontSize)] as const);for(const [el,size] of sizes) el.style.fontSize=(size*2)+'px'});expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBeTruthy()
 }
 expect(errors).toEqual([])
 writeFileSync(resolve(folder,`planning-${info.project.name}.json`),JSON.stringify({mode:live?'real-amap':'explicit-user-test-input',original:original.result,final:run,trip,personal_travel_claimed:false,ticket_source:'manual-software-test-declarations',model_called:false},null,2))
})
