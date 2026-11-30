export const isAccountMode = import.meta.env.VITE_AUTH_MODE === 'accounts'
export interface SessionUser { id:string; username:string; display_name:string; role:string }
let accountUser:SessionUser|null=null
let csrf=''
let generation=0
let lastIdentity=''
const channel=isAccountMode && typeof BroadcastChannel!=='undefined' ? new BroadcastChannel('voyaura-identity') : null
channel?.addEventListener('message',(event)=>{
 if(event.data?.kind==='logout' || (event.data?.kind==='identity' && accountUser && event.data.id!==accountUser.id)){
  clearSession();generation++;accountUser=null;csrf=''
  window.dispatchEvent(new CustomEvent('voyaura-account-state',{detail:{kind:'switched'}}))
 } else if(event.data?.kind==='identity' && accountUser && event.data.id===accountUser.id){
  window.dispatchEvent(new CustomEvent('voyaura-account-state',{detail:{kind:'refresh'}}))
 }
})
export function sessionGeneration(){return generation}
export function getSessionUser(){return accountUser}
export function getCsrfToken(){return csrf}
export function hasAccessSession(){return isAccountMode ? Boolean(accountUser) : Boolean(getAccessToken())}
export function acceptAccountSession(value:{user:SessionUser;csrf_token:string},broadcast=true){
 const switched=Boolean(lastIdentity && lastIdentity!==value.user.id)
 if(switched) clearSession()
 generation++;accountUser=value.user;csrf=value.csrf_token;lastIdentity=value.user.id
 setOwnerUsername(value.user.username)
 if(broadcast)channel?.postMessage({kind:'identity',id:value.user.id})
 if(switched)window.dispatchEvent(new CustomEvent('voyaura-account-state',{detail:{kind:'switched'}}))
}
export function expireAccountSession(){
 if(!isAccountMode||!accountUser)return
 generation++;accountUser=null;csrf=''
 window.dispatchEvent(new CustomEvent('voyaura-account-state',{detail:{kind:'expired'}}))
}
export function endAccountSession(){
 channel?.postMessage({kind:'logout'})
 clearSession();generation++;accountUser=null;csrf='';lastIdentity=''
 window.dispatchEvent(new CustomEvent('voyaura-account-state',{detail:{kind:'logout'}}))
}

const TOKEN_KEY = 'voyaura.access-token'
const USER_KEY = 'voyaura.owner'

export function getAccessToken(): string {
  return isAccountMode ? '' : sessionStorage.getItem(TOKEN_KEY) ?? ''
}

export function setAccessToken(token: string): void {
  if (token.trim()) sessionStorage.setItem(TOKEN_KEY, token.trim())
  else sessionStorage.removeItem(TOKEN_KEY)
}

export function getOwnerUsername(): string {
  return sessionStorage.getItem(USER_KEY) ?? 'AuroraRovella'
}

export function setOwnerUsername(username: string): void {
  sessionStorage.setItem(USER_KEY, username)
}

export function clearSession(): void {
  for (const key of Object.keys(sessionStorage)) {
    if (key.startsWith('voyaura.r2.pending.')) sessionStorage.removeItem(key)
  }
  sessionStorage.removeItem(TOKEN_KEY)
  sessionStorage.removeItem(USER_KEY)
}
