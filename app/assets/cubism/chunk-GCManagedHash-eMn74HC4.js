import{G as O,L as tt,N as et,a as rt,b as it,f as nt,i as U,l as at,n as st,p as ot,r as V,u as ut,x as lt}from"./chunk-CanvasPool-HOrsAzrf.js";var G=class{constructor(r){typeof r=="number"?this.rawBinaryData=new ArrayBuffer(r):r instanceof Uint8Array?this.rawBinaryData=r.buffer:this.rawBinaryData=r,this.uint32View=new Uint32Array(this.rawBinaryData),this.float32View=new Float32Array(this.rawBinaryData),this.size=this.rawBinaryData.byteLength}get int8View(){return this._int8View||(this._int8View=new Int8Array(this.rawBinaryData)),this._int8View}get uint8View(){return this._uint8View||(this._uint8View=new Uint8Array(this.rawBinaryData)),this._uint8View}get int16View(){return this._int16View||(this._int16View=new Int16Array(this.rawBinaryData)),this._int16View}get int32View(){return this._int32View||(this._int32View=new Int32Array(this.rawBinaryData)),this._int32View}get float64View(){return this._float64Array||(this._float64Array=new Float64Array(this.rawBinaryData)),this._float64Array}get bigUint64View(){return this._bigUint64Array||(this._bigUint64Array=new BigUint64Array(this.rawBinaryData)),this._bigUint64Array}view(r){return this[`${r}View`]}destroy(){this.rawBinaryData=null,this.uint32View=null,this.float32View=null,this.uint16View=null,this._int8View=null,this._uint8View=null,this._int16View=null,this._int32View=null,this._float64Array=null,this._bigUint64Array=null}static sizeOf(r){switch(r){case"int8":case"uint8":return 1;case"int16":case"uint16":return 2;case"int32":case"uint32":case"float32":return 4;default:throw new Error(`${r} isn't a valid view type`)}}};function D(r,t,e,i){if(e??(e=0),i??(i=Math.min(r.byteLength-e,t.byteLength)),!(e&7)&&!(i&7)){const n=i/8;new Float64Array(t,0,n).set(new Float64Array(r,e,n))}else if(!(e&3)&&!(i&3)){const n=i/4;new Float32Array(t,0,n).set(new Float32Array(r,e,n))}else new Uint8Array(t).set(new Uint8Array(r,e,i))}var ct={normal:"normal-npm",add:"add-npm",screen:"screen-npm"},ht=(r=>(r[r.DISABLED=0]="DISABLED",r[r.RENDERING_MASK_ADD=1]="RENDERING_MASK_ADD",r[r.MASK_ACTIVE=2]="MASK_ACTIVE",r[r.INVERSE_MASK_ACTIVE=3]="INVERSE_MASK_ACTIVE",r[r.RENDERING_MASK_REMOVE=4]="RENDERING_MASK_REMOVE",r[r.NONE=5]="NONE",r))(ht||{});function E(r,t){return t.alphaMode==="no-premultiply-alpha"&&ct[r]||r}var ft=["precision mediump float;","void main(void){","float test = 0.1;","%forloop%","gl_FragColor = vec4(0.0);","}"].join(`
`);function dt(r){let t="";for(let e=0;e<r;++e)e>0&&(t+=`
else `),e<r-1&&(t+=`if(test == ${e}.0){}`);return t}function vt(r,t){if(r===0)throw new Error("Invalid value of `0` passed to `checkMaxIfStatementsInShader`");const e=t.createShader(t.FRAGMENT_SHADER);try{for(;;){const i=ft.replace(/%forloop%/gi,dt(r));if(t.shaderSource(e,i),t.compileShader(e),!t.getShaderParameter(e,t.COMPILE_STATUS))r=r/2|0;else break}}finally{t.deleteShader(e)}return r}var B=null;function mt(){if(B)return B;const r=ot();return B=r.getParameter(r.MAX_TEXTURE_IMAGE_UNITS),B=vt(B,r),r.getExtension("WEBGL_lose_context")?.loseContext(),B}var pt=class{constructor(){this.ids=Object.create(null),this.textures=[],this.count=0}clear(){for(let r=0;r<this.count;r++){const t=this.textures[r];this.textures[r]=null,this.ids[t.uid]=null}this.count=0}},xt=class{constructor(){this.renderPipeId="batch",this.action="startBatch",this.start=0,this.size=0,this.textures=new pt,this.blendMode="normal",this.topology="triangle-strip",this.canBundle=!0}destroy(){this.textures=null,this.gpuBindGroup=null,this.bindGroup=null,this.batcher=null,this.elements=null}},I=[],P=0;it.register({clear:()=>{if(I.length>0)for(const r of I)r&&r.destroy();I.length=0,P=0}});function R(){return P>0?I[--P]:new xt}function $(r){r.elements=null,I[P++]=r}var w=0,X=class Y{constructor(t){this.uid=tt("batcher"),this.dirty=!0,this.batchIndex=0,this.batches=[],this._elements=[],t={...Y.defaultOptions,...t},t.maxTextures||(et("v8.8.0","maxTextures is a required option for Batcher now, please pass it in the options"),t.maxTextures=mt());const{maxTextures:e,attributesInitialSize:i,indicesInitialSize:n}=t;this.attributeBuffer=new G(i*4),this.indexBuffer=new Uint16Array(n),this.maxTextures=e}begin(){this.elementSize=0,this.elementStart=0,this.indexSize=0,this.attributeSize=0;for(let t=0;t<this.batchIndex;t++)$(this.batches[t]);this.batchIndex=0,this._batchIndexStart=0,this._batchIndexSize=0,this.dirty=!0}add(t){this._elements[this.elementSize++]=t,t._indexStart=this.indexSize,t._attributeStart=this.attributeSize,t._batcher=this,this.indexSize+=t.indexSize,this.attributeSize+=t.attributeSize*this.vertexSize}checkAndUpdateTexture(t,e){const i=t._batch.textures.ids[e._source.uid];return!i&&i!==0?!1:(t._textureId=i,t.texture=e,!0)}updateElement(t){this.dirty=!0;const e=this.attributeBuffer;t.packAsQuad?this.packQuadAttributes(t,e.float32View,e.uint32View,t._attributeStart,t._textureId):this.packAttributes(t,e.float32View,e.uint32View,t._attributeStart,t._textureId)}break(t){const e=this._elements;if(!e[this.elementStart])return;let i=R(),n=i.textures;n.clear();const o=e[this.elementStart];let l=E(o.blendMode,o.texture._source),s=o.topology;this.attributeSize*4>this.attributeBuffer.size&&this._resizeAttributeBuffer(this.attributeSize*4),this.indexSize>this.indexBuffer.length&&this._resizeIndexBuffer(this.indexSize);const u=this.attributeBuffer.float32View,c=this.attributeBuffer.uint32View,x=this.indexBuffer;let f=this._batchIndexSize,d=this._batchIndexStart,_="startBatch",m=[];const b=this.maxTextures;for(let g=this.elementStart;g<this.elementSize;++g){const a=e[g];e[g]=null;const v=a.texture._source,h=E(a.blendMode,v),p=l!==h||s!==a.topology;if(v._batchTick===w&&!p){a._textureId=v._textureBindLocation,f+=a.indexSize,a.packAsQuad?(this.packQuadAttributes(a,u,c,a._attributeStart,a._textureId),this.packQuadIndex(x,a._indexStart,a._attributeStart/this.vertexSize)):(this.packAttributes(a,u,c,a._attributeStart,a._textureId),this.packIndex(a,x,a._indexStart,a._attributeStart/this.vertexSize)),a._batch=i,m.push(a);continue}(n.count>=b||p)&&(this._finishBatch(i,d,f-d,n,l,s,t,_,m),_="renderBatch",d=f,l=h,s=a.topology,i=R(),n=i.textures,n.clear(),m=[],++w),v._batchTick=w,a._textureId=v._textureBindLocation=n.count,n.ids[v.uid]=n.count,n.textures[n.count++]=v,a._batch=i,m.push(a),f+=a.indexSize,a.packAsQuad?(this.packQuadAttributes(a,u,c,a._attributeStart,a._textureId),this.packQuadIndex(x,a._indexStart,a._attributeStart/this.vertexSize)):(this.packAttributes(a,u,c,a._attributeStart,a._textureId),this.packIndex(a,x,a._indexStart,a._attributeStart/this.vertexSize))}n.count>0&&(this._finishBatch(i,d,f-d,n,l,s,t,_,m),d=f,++w),this.elementStart=this.elementSize,this._batchIndexStart=d,this._batchIndexSize=f}_finishBatch(t,e,i,n,o,l,s,u,c){t.gpuBindGroup=null,t.bindGroup=null,t.action=u,t.batcher=this,t.textures=n,t.blendMode=o,t.topology=l,t.start=e,t.size=i,t.elements=c,++w,this.batches[this.batchIndex++]=t,s.add(t)}finish(t){this.break(t)}ensureAttributeBuffer(t){t*4<=this.attributeBuffer.size||this._resizeAttributeBuffer(t*4)}ensureIndexBuffer(t){t<=this.indexBuffer.length||this._resizeIndexBuffer(t)}_resizeAttributeBuffer(t){const e=Math.max(t,this.attributeBuffer.size*2),i=new G(e);D(this.attributeBuffer.rawBinaryData,i.rawBinaryData),this.attributeBuffer=i}_resizeIndexBuffer(t){const e=this.indexBuffer;let i=Math.max(t,e.length*1.5);i+=i%2;const n=i>65535?new Uint32Array(i):new Uint16Array(i);if(n.BYTES_PER_ELEMENT!==e.BYTES_PER_ELEMENT)for(let o=0;o<e.length;o++)n[o]=e[o];else D(e.buffer,n.buffer);this.indexBuffer=n}packQuadIndex(t,e,i){t[e]=i+0,t[e+1]=i+1,t[e+2]=i+2,t[e+3]=i+0,t[e+4]=i+2,t[e+5]=i+3}packIndex(t,e,i,n){const o=t.indices,l=t.indexSize,s=t.indexOffset,u=t.attributeOffset;for(let c=0;c<l;c++)e[i++]=n+o[c+s]-u}destroy(t={}){if(this.batches!==null){for(let e=0;e<this.batchIndex;e++)$(this.batches[e]);this.batches=null,this.geometry.destroy(!0),this.geometry=null,t.shader&&(this.shader?.destroy(),this.shader=null);for(let e=0;e<this._elements.length;e++)this._elements[e]&&(this._elements[e]._batch=null);this._elements=null,this.indexBuffer=null,this.attributeBuffer.destroy(),this.attributeBuffer=null}}};X.defaultOptions={maxTextures:null,attributesInitialSize:4,indicesInitialSize:6};var gt=X,_t=new Float32Array(1),bt=new Uint32Array(1),St=class extends st{constructor(){const r=new V({data:_t,label:"attribute-batch-buffer",usage:U.VERTEX|U.COPY_DST,shrinkToFit:!1}),t=new V({data:bt,label:"index-batch-buffer",usage:U.INDEX|U.COPY_DST,shrinkToFit:!1}),e=24;super({attributes:{aPosition:{buffer:r,format:"float32x2",stride:e,offset:0},aUV:{buffer:r,format:"float32x2",stride:e,offset:8},aColor:{buffer:r,format:"unorm8x4",stride:e,offset:16},aTextureIdAndRound:{buffer:r,format:"uint16x2",stride:e,offset:20}},indexBuffer:t})}};function k(r,t,e){if(r)for(const i in r){const n=t[i.toLocaleLowerCase()];if(n){let o=r[i];i==="header"&&(o=o.replace(/@in\s+[^;]+;\s*/g,"").replace(/@out\s+[^;]+;\s*/g,"")),e&&n.push(`//----${e}----//`),n.push(o)}else lt(`${i} placement hook does not exist in shader`)}}var yt=/\{\{(.*?)\}\}/g;function H(r){const t={};return(r.match(yt)?.map(e=>e.replace(/[{()}]/g,""))??[]).forEach(e=>{t[e]=[]}),t}function j(r,t){let e;const i=/@in\s+([^;]+);/g;for(;(e=i.exec(r))!==null;)t.push(e[1])}function F(r,t,e=!1){const i=[];j(t,i),r.forEach(s=>{s.header&&j(s.header,i)});const n=i;e&&n.sort();const o=n.map((s,u)=>`       @location(${u}) ${s},`).join(`
`);let l=t.replace(/@in\s+[^;]+;\s*/g,"");return l=l.replace("{{in}}",`
${o}
`),l}function N(r,t){let e;const i=/@out\s+([^;]+);/g;for(;(e=i.exec(r))!==null;)t.push(e[1])}function Bt(r){const t=/\b(\w+)\s*:/g.exec(r);return t?t[1]:""}function wt(r){return r.replace(/@.*?\s+/g,"")}function At(r,t){const e=[];N(t,e),r.forEach(u=>{u.header&&N(u.header,e)});let i=0;const n=e.sort().map(u=>u.indexOf("builtin")>-1?u:`@location(${i++}) ${u}`).join(`,
`),o=e.sort().map(u=>`       var ${wt(u)};`).join(`
`),l=`return VSOutput(
            ${e.sort().map(u=>` ${Bt(u)}`).join(`,
`)});`;let s=t.replace(/@out\s+[^;]+;\s*/g,"");return s=s.replace("{{struct}}",`
${n}
`),s=s.replace("{{start}}",`
${o}
`),s=s.replace("{{return}}",`
${l}
`),s}function Q(r,t){let e=r;for(const i in t){const n=t[i];n.join(`
`).length?e=e.replace(`{{${i}}}`,`//-----${i} START-----//
${n.join(`
`)}
//----${i} FINISH----//`):e=e.replace(`{{${i}}}`,"")}return e}var S=Object.create(null),z=new Map,It=0;function Ut({template:r,bits:t}){const e=q(r,t);if(S[e])return S[e];const{vertex:i,fragment:n}=zt(r,t);return S[e]=J(i,n,t),S[e]}function Pt({template:r,bits:t}){const e=q(r,t);return S[e]||(S[e]=J(r.vertex,r.fragment,t)),S[e]}function zt(r,t){const e=t.map(l=>l.vertex).filter(l=>!!l),i=t.map(l=>l.fragment).filter(l=>!!l);let n=F(e,r.vertex,!0);n=At(e,n);const o=F(i,r.fragment,!0);return{vertex:n,fragment:o}}function q(r,t){return t.map(e=>(z.has(e)||z.set(e,It++),z.get(e))).sort((e,i)=>e-i).join("-")+r.vertex+r.fragment}function J(r,t,e){const i=H(r),n=H(t);return e.forEach(o=>{k(o.vertex,i,o.name),k(o.fragment,n,o.name)}),{vertex:Q(r,i),fragment:Q(t,n)}}var Ct=`
    @in aPosition: vec2<f32>;
    @in aUV: vec2<f32>;

    @out @builtin(position) vPosition: vec4<f32>;
    @out vUV : vec2<f32>;
    @out vColor : vec4<f32>;

    {{header}}

    struct VSOutput {
        {{struct}}
    };

    @vertex
    fn main( {{in}} ) -> VSOutput {

        var worldTransformMatrix = globalUniforms.uWorldTransformMatrix;
        var modelMatrix = mat3x3<f32>(
            1.0, 0.0, 0.0,
            0.0, 1.0, 0.0,
            0.0, 0.0, 1.0
          );
        var position = aPosition;
        var uv = aUV;

        {{start}}

        vColor = vec4<f32>(1., 1., 1., 1.);

        {{main}}

        vUV = uv;

        var modelViewProjectionMatrix = globalUniforms.uProjectionMatrix * worldTransformMatrix * modelMatrix;

        vPosition =  vec4<f32>((modelViewProjectionMatrix *  vec3<f32>(position, 1.0)).xy, 0.0, 1.0);

        vColor *= globalUniforms.uWorldColorAlpha;

        {{end}}

        {{return}}
    };
`,Tt=`
    @in vUV : vec2<f32>;
    @in vColor : vec4<f32>;

    {{header}}

    @fragment
    fn main(
        {{in}}
      ) -> @location(0) vec4<f32> {

        {{start}}

        var outColor:vec4<f32>;

        {{main}}

        var finalColor:vec4<f32> = outColor * vColor;

        {{end}}

        return finalColor;
      };
`,Mt=`
    in vec2 aPosition;
    in vec2 aUV;

    out vec4 vColor;
    out vec2 vUV;

    {{header}}

    void main(void){

        mat3 worldTransformMatrix = uWorldTransformMatrix;
        mat3 modelMatrix = mat3(
            1.0, 0.0, 0.0,
            0.0, 1.0, 0.0,
            0.0, 0.0, 1.0
          );
        vec2 position = aPosition;
        vec2 uv = aUV;

        {{start}}

        vColor = vec4(1.);

        {{main}}

        vUV = uv;

        mat3 modelViewProjectionMatrix = uProjectionMatrix * worldTransformMatrix * modelMatrix;

        gl_Position = vec4((modelViewProjectionMatrix * vec3(position, 1.0)).xy, 0.0, 1.0);

        vColor *= uWorldColorAlpha;

        {{end}}
    }
`,Vt=`

    in vec4 vColor;
    in vec2 vUV;

    out vec4 finalColor;

    {{header}}

    void main(void) {

        {{start}}

        vec4 outColor;

        {{main}}

        finalColor = outColor * vColor;

        {{end}}
    }
`,Gt={name:"global-uniforms-bit",vertex:{header:`
        struct GlobalUniforms {
            uProjectionMatrix:mat3x3<f32>,
            uWorldTransformMatrix:mat3x3<f32>,
            uWorldColorAlpha: vec4<f32>,
            uResolution: vec2<f32>,
        }

        @group(0) @binding(0) var<uniform> globalUniforms : GlobalUniforms;
        `}},Dt={name:"global-uniforms-bit",vertex:{header:`
          uniform mat3 uProjectionMatrix;
          uniform mat3 uWorldTransformMatrix;
          uniform vec4 uWorldColorAlpha;
          uniform vec2 uResolution;
        `}};function Et({bits:r,name:t}){const e=Ut({template:{fragment:Tt,vertex:Ct},bits:[Gt,...r]});return ut.from({name:t,vertex:{source:e.vertex,entryPoint:"main"},fragment:{source:e.fragment,entryPoint:"main"}})}function Rt({bits:r,name:t}){return new nt({name:t,...Pt({template:{vertex:Mt,fragment:Vt},bits:[Dt,...r]})})}var $t={name:"color-bit",vertex:{header:`
            @in aColor: vec4<f32>;
        `,main:`
            vColor *= vec4<f32>(aColor.rgb * aColor.a, aColor.a);
        `}},kt={name:"color-bit",vertex:{header:`
            in vec4 aColor;
        `,main:`
            vColor *= vec4(aColor.rgb * aColor.a, aColor.a);
        `}},C={};function Ht(r){const t=[];if(r===1)t.push("@group(1) @binding(0) var textureSource1: texture_2d<f32>;"),t.push("@group(1) @binding(1) var textureSampler1: sampler;");else{let e=0;for(let i=0;i<r;i++)t.push(`@group(1) @binding(${e++}) var textureSource${i+1}: texture_2d<f32>;`),t.push(`@group(1) @binding(${e++}) var textureSampler${i+1}: sampler;`)}return t.join(`
`)}function jt(r){const t=[];if(r===1)t.push("outColor = textureSampleGrad(textureSource1, textureSampler1, vUV, uvDx, uvDy);");else{t.push("switch vTextureId {");for(let e=0;e<r;e++)e===r-1?t.push("  default:{"):t.push(`  case ${e}:{`),t.push(`      outColor = textureSampleGrad(textureSource${e+1}, textureSampler${e+1}, vUV, uvDx, uvDy);`),t.push("      break;}");t.push("}")}return t.join(`
`)}function Ft(r){return C[r]||(C[r]={name:"texture-batch-bit",vertex:{header:`
                @in aTextureIdAndRound: vec2<u32>;
                @out @interpolate(flat) vTextureId : u32;
            `,main:`
                vTextureId = aTextureIdAndRound.y;
            `,end:`
                if(aTextureIdAndRound.x == 1)
                {
                    vPosition = vec4<f32>(roundPixels(vPosition.xy, globalUniforms.uResolution), vPosition.zw);
                }
            `},fragment:{header:`
                @in @interpolate(flat) vTextureId: u32;

                ${Ht(r)}
            `,main:`
                var uvDx = dpdx(vUV);
                var uvDy = dpdy(vUV);

                ${jt(r)}
            `}}),C[r]}var T={};function Nt(r){const t=[];for(let e=0;e<r;e++)e>0&&t.push("else"),e<r-1&&t.push(`if(vTextureId < ${e}.5)`),t.push("{"),t.push(`	outColor = texture(uTextures[${e}], vUV);`),t.push("}");return t.join(`
`)}function Qt(r){return T[r]||(T[r]={name:"texture-batch-bit",vertex:{header:`
                in vec2 aTextureIdAndRound;
                out float vTextureId;

            `,main:`
                vTextureId = aTextureIdAndRound.y;
            `,end:`
                if(aTextureIdAndRound.x == 1.)
                {
                    gl_Position.xy = roundPixels(gl_Position.xy, uResolution);
                }
            `},fragment:{header:`
                in float vTextureId;

                uniform sampler2D uTextures[${r}];

            `,main:`

                ${Nt(r)}
            `}}),T[r]}var Kt={name:"round-pixels-bit",vertex:{header:`
            fn roundPixels(position: vec2<f32>, targetSize: vec2<f32>) -> vec2<f32>
            {
                return (floor(((position * 0.5 + 0.5) * targetSize) + 0.5) / targetSize) * 2.0 - 1.0;
            }
        `}},Wt={name:"round-pixels-bit",vertex:{header:`
            vec2 roundPixels(vec2 position, vec2 targetSize)
            {
                return (floor(((position * 0.5 + 0.5) * targetSize) + 0.5) / targetSize) * 2.0 - 1.0;
            }
        `}},K={};function Xt(r){let t=K[r];if(t)return t;const e=new Int32Array(r);for(let i=0;i<r;i++)e[i]=i;return t=K[r]=new at({uTextures:{value:e,type:"i32",size:r}},{isStatic:!0}),t}var W=class extends rt{constructor(r){const t=Rt({name:"batch",bits:[kt,Qt(r),Wt]}),e=Et({name:"batch",bits:[$t,Ft(r),Kt]});super({glProgram:t,gpuProgram:e,resources:{batchSamplers:Xt(r)}}),this.maxTextures=r}},A=null,Z=class L extends gt{constructor(t){super(t),this.geometry=new St,this.name=L.extension.name,this.vertexSize=6,A??(A=new W(t.maxTextures)),this.shader=A}packAttributes(t,e,i,n,o){const l=o<<16|t.roundPixels&65535,s=t.transform,u=s.a,c=s.b,x=s.c,f=s.d,d=s.tx,_=s.ty,{positions:m,uvs:b}=t,g=t.color,a=t.attributeOffset,v=a+t.attributeSize;for(let h=a;h<v;h++){const p=h*2,y=m[p],M=m[p+1];e[n++]=u*y+x*M+d,e[n++]=f*M+c*y+_,e[n++]=b[p],e[n++]=b[p+1],i[n++]=g,i[n++]=l}}packQuadAttributes(t,e,i,n,o){const l=t.texture,s=t.transform,u=s.a,c=s.b,x=s.c,f=s.d,d=s.tx,_=s.ty,m=t.bounds,b=m.maxX,g=m.minX,a=m.maxY,v=m.minY,h=l.uvs,p=t.color,y=o<<16|t.roundPixels&65535;e[n+0]=u*g+x*v+d,e[n+1]=f*v+c*g+_,e[n+2]=h.x0,e[n+3]=h.y0,i[n+4]=p,i[n+5]=y,e[n+6]=u*b+x*v+d,e[n+7]=f*v+c*b+_,e[n+8]=h.x1,e[n+9]=h.y1,i[n+10]=p,i[n+11]=y,e[n+12]=u*b+x*a+d,e[n+13]=f*a+c*b+_,e[n+14]=h.x2,e[n+15]=h.y2,i[n+16]=p,i[n+17]=y,e[n+18]=u*g+x*a+d,e[n+19]=f*a+c*g+_,e[n+20]=h.x3,e[n+21]=h.y3,i[n+22]=p,i[n+23]=y}_updateMaxTextures(t){this.shader.maxTextures!==t&&(A=new W(t),this.shader=A)}destroy(){this.shader=null,super.destroy()}};Z.extension={type:[O.Batcher],name:"default"};var qt=Z,Jt=class{constructor(r){this.items=Object.create(null);const{renderer:t,type:e,onUnload:i,priority:n,name:o}=r;this._renderer=t,t.gc.addResourceHash(this,"items",e,n??0),this._onUnload=i,this.name=o}add(r){return this.items[r.uid]?!1:(this.items[r.uid]=r,r.once("unload",this.remove,this),r._gcLastUsed=this._renderer.gc.now,!0)}remove(r,...t){if(!this.items[r.uid])return;const e=r._gpuData[this._renderer.uid];e&&(this._onUnload?.(r,...t),r.off("unload",this.remove,this),e.destroy(),r._gpuData[this._renderer.uid]=null,this.items[r.uid]=null)}removeAll(...r){Object.values(this.items).forEach(t=>t&&this.remove(t,...r))}destroy(...r){this.removeAll(...r),this.items=Object.create(null),this._renderer=null,this._onUnload=null}};export{Wt as a,$t as c,Et as d,vt as f,Kt as i,kt as l,D as m,qt as n,Ft as o,ht as p,Xt as r,Qt as s,Jt as t,Rt as u};
