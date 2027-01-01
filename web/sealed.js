// Portable backups. The passphrase never leaves this page or enters saved settings.
// Format v1: magic, random salt, random IV, then the authenticated ZIP + 128-bit tag.
const magic=new TextEncoder().encode('CLENS01!');
const size=magic.length+16+12;
const max=512*1024*1024;

export async function protect(blob,pass,opening=false){
 if(!globalThis.crypto?.subtle)throw Error('当前环境不可用，请使用本机浏览器。');
 if(!pass||pass.length>512||(!opening&&Array.from(pass).length<10))throw Error('请使用 10 至 512 个字符的口令。');
 if(!blob.size||blob.size>max+(opening?size+16:0))throw Error('便携加密文件仅支持不超过 512 MiB 的压缩包。');
 const head=opening?new Uint8Array(await blob.slice(0,size).arrayBuffer()):crypto.getRandomValues(new Uint8Array(size));
 if(opening){
  if(blob.size<=size+16||!magic.every((x,i)=>x===head[i]))throw Error('文件不是有效的 Codex Lens 加密备份。');
 }else head.set(magic);
 const salt=head.subarray(magic.length,magic.length+16),iv=head.subarray(magic.length+16);
 const action=opening?'decrypt':'encrypt';
 const secret=new TextEncoder().encode(pass);
 const raw=await crypto.subtle.importKey('raw',secret,'PBKDF2',false,['deriveKey']);
 secret.fill(0);
 const key=await crypto.subtle.deriveKey({name:'PBKDF2',hash:'SHA-256',salt,iterations:600000},raw,{name:'AES-GCM',length:256},false,[action]);
 const bytes=await blob.slice(opening?size:0).arrayBuffer();
 try{
  const out=await crypto.subtle[action]({name:'AES-GCM',iv,additionalData:head,tagLength:128},key,bytes);
  return new Blob(opening?[out]:[head,out],{type:opening?'application/zip':'application/octet-stream'})
 }catch{throw Error(opening?'口令错误或文件已损坏，账本未修改。':'加密失败，请检查可用内存。')}
}
