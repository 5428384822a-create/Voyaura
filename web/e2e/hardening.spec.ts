/** Actual API/database maintenance and actual browser network failure; no response stubs. */
import { test,expect } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import { resolve } from 'node:path'
import { randomUUID } from 'node:crypto'
import { mkdirSync } from 'node:fs'
const api=process.env.VOYAURA_E2E_API_URL!,token=process.env.VOYAURA_E2E_TOKEN!,headers={Authorization:`Bearer ${token}`}
const output=resolve('../.local/hardening-browser-shots');mkdirSync(output,{recursive:true})
const maintenance=(mode:string)=>execFileSync(process.env.VOYAURA_E2E_PYTHON!,[resolve('../scripts/e2e_maintenance.py'),mode],{env:process.env,encoding:'utf8'})
test('运行加固：维护失败保留费用草稿→恢复重试→真实断网→在线重试仅修改一次',async({page,context,request},info)=>{
 test.setTimeout(70000);const errors:string[]=[];page.on('pageerror',e=>errors.push(e.message))
 const res=await request.post(`${api}/agent/runs`,{headers,data:{client_request_id:randomUUID(),kind:'plan',goal:'[加固软件验收] 网络与维护恢复',start_date:'2026-12-10',days:1,allow_external:false,allow_model:false,candidates:[{name:'[验收]公园',longitude:113.3,latitude:23.1}]}})
 expect(res.status()).toBe(201);const run=await res.json()
 await page.addInitScript(value=>{sessionStorage.setItem('voyaura.access-token',value);sessionStorage.setItem('voyaura.owner','AuroraRovella')},token)
 await page.goto(`/plan?run=${run.id}`)
 const panel=page.getByRole('region',{name:'费用与日期核对'})
 await panel.getByText('补充费用与日期信息',{exact:true}).click()
 await panel.getByLabel('核算全程预算',{exact:true}).fill('350')
 try {
  maintenance('pause')
  await panel.getByRole('button',{name:'应用费用与日期核对',exact:true}).click()
  await expect(page.locator('[role=alert]').first()).toContainText('正在维护')
  await expect(panel.getByLabel('核算全程预算',{exact:true})).toHaveValue('350')
  expect((await(await request.get(`${api}/agent/runs/${run.id}`,{headers})).json()).revision).toBe(1)
  await page.screenshot({path:resolve(output,`maintenance-${info.project.name}.png`),fullPage:true})
 } finally {maintenance('resume')}
 await panel.getByRole('button',{name:'应用费用与日期核对',exact:true}).click()
 await expect(page.locator('.revision-label')).toContainText('2')
 await panel.getByLabel('核算全程预算',{exact:true}).fill('360')
 await context.setOffline(true)
 await panel.getByRole('button',{name:'应用费用与日期核对',exact:true}).click()
 await expect(page.locator('[role=alert]').first()).toBeVisible()
 await expect(panel.getByLabel('核算全程预算',{exact:true})).toHaveValue('360')
 await context.setOffline(false)
 await panel.getByRole('button',{name:'应用费用与日期核对',exact:true}).focus()
 await page.keyboard.press('Enter')
 await expect(page.locator('.revision-label')).toContainText('3')
 const final=await(await request.get(`${api}/agent/runs/${run.id}`,{headers})).json()
 expect(final.request.budget_yuan).toBe(360);expect(final.revision).toBe(3)
 await page.screenshot({path:resolve(output,`recovered-${info.project.name}.png`),fullPage:true})
 expect(errors).toEqual([])
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBeTruthy()
})
