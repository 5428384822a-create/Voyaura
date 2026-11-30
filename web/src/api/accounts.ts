import { request,ApiClientError } from './client'
import { acceptAccountSession,endAccountSession,isAccountMode,type SessionUser } from './session'
export interface AccountSession {user:SessionUser;csrf_token:string;expires_at:string;session_id:string}
export interface DeviceSession {id:string;device_label:string;created_at:string;last_seen_at:string;expires_at:string;current:boolean}
export async function initializeAccount(){
 if(!isAccountMode)return false
 const config=await request<{mode:string;registration_enabled:boolean}>('/auth/config')
 if(config.mode!=='accounts')throw new Error('页面与账户服务版本不一致，请联系维护者。')
 try{acceptAccountSession(await request<AccountSession>('/auth/session'),false);return true}
 catch(error){if(error instanceof ApiClientError&&['AUTH_REQUIRED','AUTH_SESSION_EXPIRED'].includes(error.code))return false;throw error}
}
export async function signIn(username:string,password:string){const data=await request<AccountSession>('/auth/login',{method:'POST',body:JSON.stringify({username,password})});acceptAccountSession(data);return data}
export async function signUp(username:string,password:string,display_name:string){const data=await request<AccountSession>('/auth/register',{method:'POST',body:JSON.stringify({username,password,display_name})});acceptAccountSession(data);return data}
export async function signOut(){await request('/auth/logout',{method:'POST',body:'{}'});endAccountSession()}
export const getDevices=()=>request<{items:DeviceSession[]}>('/auth/sessions')
export const revokeDevice=(id:string)=>request(`/auth/sessions/${encodeURIComponent(id)}`,{method:'DELETE'})
export const revokeOtherDevices=()=>request('/auth/sessions/revoke-others',{method:'POST',body:'{}'})
