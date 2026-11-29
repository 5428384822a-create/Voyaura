/** Real browser+HTTP+DB. Authored test places are not live map evidence. No route interception. */
import { test, expect } from '@playwright/test'
import { mkdirSync } from 'node:fs'
import { randomUUID } from 'node:crypto'
import { fileURLToPath } from 'node:url'

const token=process.env.VOYAURA_E2E_TOKEN!
const api=process.env.VOYAURA_E2E_API_URL!
const headers={Authorization:`Bearer ${token}`}
const folder=new URL('../../.local/r1-browser-shots/',import.meta.url)
mkdirSync(folder,{recursive:true})

test('R1：条件核对→活动编辑→正式行程→只读恢复→修订同一行程并保留历史',async({page,request},info)=>{
 test.setTimeout(100000)
 const errors:string[]=[]
 page.on('dialog',dialog=>dialog.accept())
 page.on('pageerror',e=>errors.push(e.message))
 await page.addInitScript(value=>{sessionStorage.setItem('voyaura.access-token',value);sessionStorage.setItem('voyaura.owner','AuroraRovella')},token)
 await page.goto('/plan')
 await page.locator('.xiaoxi-travel-chat-disclosure > summary').click()
 await page.getByLabel('旅行对话',{exact:true}).fill('广州三天轻松逛公园，预算500元')
 await page.locator('.xiaoxi-travel-chat-form').getByRole('button',{name:'发送',exact:true}).click()
 await page.getByRole('button',{name:'核对旅行条件',exact:true}).click()
 await expect(page.getByRole('region',{name:'核对旅行条件'})).toBeVisible()
 await expect(page.locator('.r1-requirement-preview')).toContainText('预算上限')
 await expect(page.getByLabel('旅行天数',{exact:true})).toHaveValue('2')
 await page.getByRole('button',{name:'应用到规划表单',exact:true}).click()
 await expect(page.getByLabel('旅行天数',{exact:true})).toHaveValue('3')
 const created=await request.post(`${api}/agent/runs`,{headers,data:{
  client_request_id:randomUUID(),kind:'plan',goal:'[R1浏览器验收输入] 仅验证真实HTTP和数据库，不代表已到访',
  city_adcode:'440100',city_name:'广州市',start_date:'2026-12-08',days:2,daily_start:'09:00',daily_end:'20:00',
  budget_yuan:null,transport:'walking',pace:'relaxed',interests:[],must_visit:[],allow_external:false,allow_model:false,
  candidates:Array.from({length:4},(_,i)=>({name:`[验收输入]地点${i+1}`,longitude:113.3+i*.002,latitude:23.1+i*.002,stay_minutes:60})),
 }})
 expect(created.status()).toBe(201)
 let run=await created.json()
 // The transient form has user edits; explicitly discard it before opening seeded HTTP data.
 await page.goto(`/plan?run=${run.id}`)
 await expect(page.locator('.result-status')).toContainText('条件草案')
 await page.getByRole('button',{name:'编辑每日安排',exact:true}).click()
 const editor=page.getByRole('region',{name:'编辑每日安排'})
 const firstName=run.result.days[0].stops[0].name as string
 await editor.getByLabel(`${firstName}的日期`,{exact:true}).selectOption('2')
 await editor.getByLabel(`${firstName}的停留分钟`,{exact:true}).fill('75')
 await editor.evaluate(el=>el.scrollIntoView({block:'start',behavior:'instant'}))
 await page.screenshot({path:fileURLToPath(new URL(`activity-${info.project.name}.png`,folder))})
 await page.getByRole('button',{name:'应用安排并检查',exact:true}).click()
 await expect(page.locator('.revision-label')).toContainText('2')
 await page.getByRole('button',{name:'核对并保存当前草案',exact:true}).click()
 await page.locator('.confirmation-card input[type=checkbox]').check()
 await page.getByRole('button',{name:'确认保存到私人档案',exact:true}).click()
 await expect(page.locator('.saved-card')).toContainText('行程第1版')
 run=await(await request.get(`${api}/agent/runs/${run.id}`,{headers})).json()
 const tripId=run.saved_trip_id
 expect(tripId).toBeTruthy()
 const beforeStats=await(await request.get(`${api}/map/overview`,{headers})).json()
 await page.reload()
 await expect(page.locator('.saved-card')).toContainText('行程第1版')
 await page.getByRole('button',{name:'我的行程',exact:true}).click()
 await page.locator(`button[data-trip-id="${tripId}"]`).click()
 await expect(page.locator('.trip-library')).toContainText('75分钟')
 await page.locator('.trip-library').evaluate(el=>el.scrollIntoView({block:'start',behavior:'instant'}))
 await page.screenshot({path:fileURLToPath(new URL(`trip-${info.project.name}.png`,folder))})
 await page.getByRole('button',{name:'打开行程与地图',exact:true}).click()
 await page.getByRole('button',{name:'继续修改行程',exact:true}).click()
 await expect(page.locator('.saved-card')).toHaveCount(0)
 await expect(page).not.toHaveURL(new RegExp(`run=${run.id}`))
 const childId=new URL(page.url()).searchParams.get('run')!
 await page.getByRole('button',{name:'编辑每日安排',exact:true}).click()
 await page.getByLabel(`${firstName}的停留分钟`,{exact:true}).fill('80')
 await page.getByRole('button',{name:'应用安排并检查',exact:true}).click()
 await page.getByRole('button',{name:'核对并保存当前草案',exact:true}).click()
 await page.locator('.confirmation-card input[type=checkbox]').check()
 await page.getByRole('button',{name:'确认保存到私人档案',exact:true}).click()
 await expect(page.locator('.saved-card')).toContainText('行程第2版')
 const child=await(await request.get(`${api}/agent/runs/${childId}`,{headers})).json()
 expect(child.saved_trip_id).toBe(tripId)
 const versions=await(await request.get(`${api}/trips/${tripId}/versions`,{headers})).json()
 expect(versions.items.map((v:{revision:number})=>v.revision)).toEqual([2,1])
 const old=await(await request.get(`${api}/agent/runs/${run.id}`,{headers})).json()
 expect(old.result).toEqual(run.result)
 const afterStats=await(await request.get(`${api}/map/overview`,{headers})).json()
 expect(afterStats.stats).toEqual(beforeStats.stats)
 await page.getByRole('button',{name:'我的',exact:true}).first().click()
 await page.locator(`button[data-trip-id="${tripId}"]`).click()
 await expect(page.locator('.trip-library')).toContainText('行程第2版')
 await page.locator('.trip-library details summary').click()
 await page.locator('.trip-library').evaluate(el=>el.scrollIntoView({block:'start',behavior:'instant'}))
 await page.screenshot({path:fileURLToPath(new URL(`versions-${info.project.name}.png`,folder))})
 expect(errors).toEqual([])
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBeTruthy()
})
