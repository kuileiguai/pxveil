import{B as S,C as v,G as _,K as k,c as I,f as B,l as M,n as O,s as A,t as E,u as U,w as F,x as z}from"./chunk-CanvasPool-HOrsAzrf.js";import{t as V}from"./chunk-canvasUtils-CLnHbML_.js";import{d,t as Y}from"./chunk-Filter-Cv731w1Z.js";var b=new S;function P(e,t){t.clear();const r=t.matrix;for(let i=0;i<e.length;i++){const n=e[i];if(n.globalDisplayStatus<7)continue;const a=n.renderGroup??n.parentRenderGroup;a?.isCachedAsTexture?t.matrix=b.copyFrom(a.textureOffsetInverseTransform).append(n.worldTransform):a?._parentCacheAsTextureRenderGroup?t.matrix=b.copyFrom(a._parentCacheAsTextureRenderGroup.inverseWorldTransform).append(n.groupTransform):t.matrix=n.worldTransform,t.addBounds(n.bounds)}return t.matrix=r,t}var q=new v;function W(e,t,r,i,n=!1,a){const s=q;s.minX=0,s.minY=0,s.maxX=e.width/i|0,s.maxY=e.height/i|0;const o=d.getOptimalTexture({width:s.width,height:s.height,resolution:i,autoGenerateMipmaps:n,scaleMode:a});return o.source.uploadMethodId="image",o.source.resource=e,o.source.alphaMode="premultiply-alpha-on-upload",o.frame.width=t/i,o.frame.height=r/i,o.source.emit("update",o.source),o.updateUvs(),o}function y(e){return typeof e.getCanvasFilterString=="function"}var L=class{constructor(){this.skip=!1,this.useClip=!1,this.filters=null,this.container=null,this.bounds=new v,this.cssFilterString=""}},G=class{constructor(e){this._filterStack=[],this._filterStackIndex=0,this._savedStates=[],this._alphaMultiplier=1,this._warnedFilterTypes=new Set,this.renderer=e}push(e){const t=this._pushFilterFrame(),r=e.filterEffect.filters;if(t.skip=!1,t.useClip=!1,t.filters=r,t.container=e.container,t.cssFilterString="",r.every(s=>!s.enabled)){t.skip=!0;return}const i=[];for(const s of r){if(!s.enabled)continue;if(!y(s)){this._warnUnsupportedFilter(s);continue}const o=s.getCanvasFilterString();if(o===null){this._warnUnsupportedFilter(s);continue}o&&i.push(o)}if(i.length===0){t.skip=!0;return}t.cssFilterString=i.join(" "),this._calculateFilterArea(e,t.bounds),t.useClip=!!e.filterEffect.filterArea;const n=this.renderer.canvasContext.activeContext,a=n.filter||"none";if(this._savedStates.push({filter:a,alphaMultiplier:this._alphaMultiplier}),t.useClip&&Number.isFinite(t.bounds.width)&&Number.isFinite(t.bounds.height)&&t.bounds.width>0&&t.bounds.height>0){const s=this.renderer.canvasContext.activeResolution||1;n.save(),n.setTransform(1,0,0,1,0,0),n.beginPath(),n.rect(t.bounds.x*s,t.bounds.y*s,t.bounds.width*s,t.bounds.height*s),n.clip()}else t.useClip=!1;t.cssFilterString&&(n.filter=a!=="none"?`${a} ${t.cssFilterString}`:t.cssFilterString)}pop(){const e=this._popFilterFrame();if(e.skip)return;const t=this._savedStates.pop();if(!t)return;const r=this.renderer.canvasContext.activeContext;e.useClip?r.restore():r.filter=t.filter,this._alphaMultiplier=t.alphaMultiplier}generateFilteredTexture({texture:e,filters:t}){if(!t?.length||t.every(p=>!p.enabled))return e;const r=[];for(const p of t){if(!p.enabled)continue;if(!y(p)){this._warnUnsupportedFilter(p);continue}const g=p.getCanvasFilterString();if(g===null){this._warnUnsupportedFilter(p);continue}g&&r.push(g)}if(r.length===0)return e;const i=V.getCanvasSource(e);if(!i)return e;const n=e.frame,a=e.source._resolution??e.source.resolution??1,s=n.width,o=n.height,{canvas:l,context:u}=E.getOptimalCanvasAndContext(s,o,a);u.setTransform(1,0,0,1,0,0),u.clearRect(0,0,l.width,l.height),r.length&&(u.filter=r.join(" "));const c=n.x*a,f=n.y*a,h=s*a,x=o*a;return u.drawImage(i,c,f,h,x,0,0,h,x),u.filter="none",u.globalAlpha=1,W(l,s,o,a)}_calculateFilterArea(e,t){if(e.renderables?P(e.renderables,t):e.filterEffect.filterArea?(t.clear(),t.addRect(e.filterEffect.filterArea),t.applyMatrix(e.container.worldTransform)):e.container.getFastGlobalBounds(!0,t),e.container){const r=(e.container.renderGroup||e.container.parentRenderGroup)?.cacheToLocalTransform;r&&t.applyMatrix(r)}}_warnUnsupportedFilter(e){const t=e?.constructor?.name||"Filter";this._warnedFilterTypes.has(t)||(this._warnedFilterTypes.add(t),console.warn(`CanvasRenderer: filter "${t}" is not supported in Canvas2D and will be skipped.`))}get alphaMultiplier(){return this._alphaMultiplier}_pushFilterFrame(){let e=this._filterStack[this._filterStackIndex];return e||(e=this._filterStack[this._filterStackIndex]=new L),this._filterStackIndex++,e}_popFilterFrame(){return this._filterStackIndex<=0?this._filterStack[0]:(this._filterStackIndex--,this._filterStack[this._filterStackIndex])}destroy(){this._filterStack=null,this._savedStates=null,this._warnedFilterTypes=null,this._alphaMultiplier=1}};G.extension={type:[_.CanvasSystem],name:"filter"};var X=`in vec2 aPosition;
out vec2 vTextureCoord;

uniform vec4 uInputSize;
uniform vec4 uOutputFrame;
uniform vec4 uOutputTexture;

vec4 filterVertexPosition( void )
{
    vec2 position = aPosition * uOutputFrame.zw + uOutputFrame.xy;
    
    position.x = position.x * (2.0 / uOutputTexture.x) - 1.0;
    position.y = position.y * (2.0*uOutputTexture.z / uOutputTexture.y) - uOutputTexture.z;

    return vec4(position, 0.0, 1.0);
}

vec2 filterTextureCoord( void )
{
    return aPosition * (uOutputFrame.zw * uInputSize.zw);
}

void main(void)
{
    gl_Position = filterVertexPosition();
    vTextureCoord = filterTextureCoord();
}
`,D=`in vec2 vTextureCoord;
out vec4 finalColor;
uniform sampler2D uTexture;
void main() {
    finalColor = texture(uTexture, vTextureCoord);
}
`,w=`struct GlobalFilterUniforms {
  uInputSize: vec4<f32>,
  uInputPixel: vec4<f32>,
  uInputClamp: vec4<f32>,
  uOutputFrame: vec4<f32>,
  uGlobalFrame: vec4<f32>,
  uOutputTexture: vec4<f32>,
};

@group(0) @binding(0) var <uniform> gfu: GlobalFilterUniforms;
@group(0) @binding(1) var uTexture: texture_2d<f32>;
@group(0) @binding(2) var uSampler: sampler;

struct VSOutput {
  @builtin(position) position: vec4<f32>,
  @location(0) uv: vec2<f32>
};

fn filterVertexPosition(aPosition: vec2<f32>) -> vec4<f32>
{
    var position = aPosition * gfu.uOutputFrame.zw + gfu.uOutputFrame.xy;

    position.x = position.x * (2.0 / gfu.uOutputTexture.x) - 1.0;
    position.y = position.y * (2.0 * gfu.uOutputTexture.z / gfu.uOutputTexture.y) - gfu.uOutputTexture.z;

    return vec4(position, 0.0, 1.0);
}

fn filterTextureCoord(aPosition: vec2<f32>) -> vec2<f32>
{
    return aPosition * (gfu.uOutputFrame.zw * gfu.uInputSize.zw);
}

@vertex
fn mainVertex(
  @location(0) aPosition: vec2<f32>,
) -> VSOutput {
  return VSOutput(
   filterVertexPosition(aPosition),
   filterTextureCoord(aPosition)
  );
}

@fragment
fn mainFragment(
  @location(0) uv: vec2<f32>,
) -> @location(0) vec4<f32> {
    return textureSample(uTexture, uSampler, uv);
}
`,j=class extends Y{constructor(){const e=U.from({vertex:{source:w,entryPoint:"mainVertex"},fragment:{source:w,entryPoint:"mainFragment"},name:"passthrough-filter"}),t=B.from({vertex:X,fragment:D,name:"passthrough-filter"});super({gpuProgram:e,glProgram:t})}},R=class{constructor(e){this._renderer=e}push(e,t,r){this._renderer.renderPipes.batch.break(r),r.add({renderPipeId:"filter",canBundle:!1,action:"pushFilter",container:t,filterEffect:e})}pop(e,t,r){this._renderer.renderPipes.batch.break(r),r.add({renderPipeId:"filter",action:"popFilter",canBundle:!1})}execute(e){e.action==="pushFilter"?this._renderer.filter.push(e):e.action==="popFilter"&&this._renderer.filter.pop()}destroy(){this._renderer=null}};R.extension={type:[_.WebGLPipes,_.WebGPUPipes,_.CanvasPipes],name:"filter"};var N=new O({attributes:{aPosition:{buffer:new Float32Array([0,0,1,0,1,1,0,1]),format:"float32x2",stride:8,offset:0}},indexBuffer:new Uint32Array([0,1,2,0,2,3])}),$=class{constructor(){this.skip=!1,this.inputTexture=null,this.backTexture=null,this.filters=null,this.bounds=new v,this.container=null,this.blendRequired=!1,this.outputRenderSurface=null,this.firstEnabledIndex=-1,this.lastEnabledIndex=-1}},C=class{constructor(e){this._filterStackIndex=0,this._filterStack=[],this._filterGlobalUniforms=new M({uInputSize:{value:new Float32Array(4),type:"vec4<f32>"},uInputPixel:{value:new Float32Array(4),type:"vec4<f32>"},uInputClamp:{value:new Float32Array(4),type:"vec4<f32>"},uOutputFrame:{value:new Float32Array(4),type:"vec4<f32>"},uGlobalFrame:{value:new Float32Array(4),type:"vec4<f32>"},uOutputTexture:{value:new Float32Array(4),type:"vec4<f32>"}}),this._globalFilterBindGroup=new I({}),this.renderer=e}init(){d.on("evict",this._unbindPassTextures,this)}get activeBackTexture(){return this._activeFilterData?.backTexture}push(e){const t=this.renderer,r=e.filterEffect.filters,i=this._pushFilterData();i.skip=!1,i.filters=r,i.container=e.container,i.outputRenderSurface=t.renderTarget.renderSurface;const n=t.renderTarget.renderTarget.colorTexture.source,a=n.resolution,s=n.antialias;if(r.every(u=>!u.enabled)){i.skip=!0;return}const o=i.bounds;if(this._calculateFilterArea(e,o),this._calculateFilterBounds(i,t.renderTarget.rootViewPort,s,a,1),i.skip)return;const l=this._getPreviousFilterData();this._setupFilterTextures(i,o,t,l)}generateFilteredTexture({texture:e,filters:t}){if(t.every(l=>!l.enabled))return e;const r=this._pushFilterData();this._activeFilterData=r,r.skip=!1,r.filters=t;const i=e.source,n=i.resolution,a=i.antialias,s=r.bounds;if(s.clear(),s.addRect(e.frame),this._calculateFilterBounds(r,s.rectangle,a,n,0),r.skip)return this._popFilterData(),e;r.outputRenderSurface=d.getOptimalTexture({width:s.width,height:s.height,resolution:r.resolution,antialias:r.antialias}),r.backTexture=F.EMPTY,r.inputTexture=e,this.renderer.renderTarget.finishRenderPass(),this._applyFiltersToTexture(r,!0);const o=r.outputRenderSurface;return o.source.alphaMode="premultiplied-alpha",this._popFilterData(),o}pop(){const e=this.renderer,t=this._popFilterData();t.skip||(e.globalUniforms.pop(),e.renderTarget.finishRenderPass(),this._activeFilterData=t,this._applyFiltersToTexture(t,!1),t.blendRequired&&d.returnTexture(t.backTexture),d.returnTexture(t.inputTexture))}getBackTexture(e,t,r){const{_resolution:i,format:n}=e.colorTexture.source,a=d.getOptimalTexture({width:t.width,height:t.height,resolution:i,format:n});return this._copyBackTexture(e,a,t,r)}_copyBackTexture(e,t,r,i){const n=t.source._resolution;let a=r.minX,s=r.minY;i&&(a-=i.minX,s-=i.minY),a=Math.floor(a*n+1e-6),s=Math.floor(s*n+1e-6);const o=Math.min(Math.ceil(r.width*n),t.source.pixelWidth),l=Math.min(Math.ceil(r.height*n),t.source.pixelHeight);return this.renderer.renderTarget.copyToTexture(e,t,{x:a,y:s},{width:o,height:l},{x:0,y:0}),t}applyFilter(e,t,r,i){const n=this.renderer,a=this._activeFilterData,s=a.outputRenderSurface===r,o=this._findClosestFilterData(),l=o?o.inputTexture.source._resolution:n.renderTarget.rootRenderTarget.colorTexture.source._resolution;let u=0,c=0;s&&o&&(u=o.bounds.minX,c=o.bounds.minY),this._updateFilterUniforms(t,r,a,u,c,l,s,i);const f=e.enabled?e:this._getPassthroughFilter();this._setupBindGroupsAndRender(f,t,n)}calculateSpriteMatrix(e,t){const r=this._activeFilterData,i=e.set(r.inputTexture._source.width,0,0,r.inputTexture._source.height,r.bounds.minX,r.bounds.minY),n=t.worldTransform.copyTo(S.shared),a=t.renderGroup||t.parentRenderGroup;return a&&a.cacheToLocalTransform&&n.prepend(a.cacheToLocalTransform),n.invert(),i.prepend(n),i.scale(1/t.texture.orig.width,1/t.texture.orig.height),i.translate(t.anchor.x,t.anchor.y),i}destroy(){this._passthroughFilter?.destroy(!0),this._passthroughFilter=null,d.off("evict",this._unbindPassTextures,this),this._globalFilterBindGroup.destroy()}_unbindPassTextures(){const e=this._globalFilterBindGroup;e.setResource(F.EMPTY.source,1),e.setResource(F.EMPTY.source.style,2),e.setResource(F.EMPTY.source,3)}_getPassthroughFilter(){return this._passthroughFilter??(this._passthroughFilter=new j),this._passthroughFilter}_setupBindGroupsAndRender(e,t,r){if(r.renderPipes.uniformBatch){const i=r.renderPipes.uniformBatch.getUboResource(this._filterGlobalUniforms);this._globalFilterBindGroup.setResource(i,0)}else this._globalFilterBindGroup.setResource(this._filterGlobalUniforms,0);this._globalFilterBindGroup.setResource(t.source,1),this._globalFilterBindGroup.setResource(t.source.style,2),e.groups[0]=this._globalFilterBindGroup,r.encoder.draw({geometry:N,shader:e,state:e._state,topology:"triangle-list"}),r.type===A.WEBGL&&r.renderTarget.finishRenderPass()}_setupFilterTextures(e,t,r,i){if(e.backTexture=F.EMPTY,e.inputTexture=d.getOptimalTexture({width:t.width,height:t.height,resolution:e.resolution,antialias:e.antialias}),e.blendRequired){r.renderTarget.finishRenderPass();const n=r.renderTarget.getRenderTarget(e.outputRenderSurface),a=n.colorTexture.source,s=d.getAlignedTexture(e.inputTexture,a._resolution,a.format);e.backTexture=this._copyBackTexture(n,s,t,i?.bounds)}r.renderTarget.bind({target:e.inputTexture,clear:!0}),r.globalUniforms.push({offset:t})}_updateFilterUniforms(e,t,r,i,n,a,s,o){const l=this._filterGlobalUniforms.uniforms,u=l.uOutputFrame,c=l.uInputSize,f=l.uInputPixel,h=l.uInputClamp,x=l.uGlobalFrame,p=l.uOutputTexture;s?(u[0]=r.bounds.minX-i,u[1]=r.bounds.minY-n):(u[0]=0,u[1]=0),u[2]=e.frame.width,u[3]=e.frame.height,c[0]=e.source.width,c[1]=e.source.height,c[2]=1/c[0],c[3]=1/c[1],f[0]=e.source.pixelWidth,f[1]=e.source.pixelHeight,f[2]=1/f[0],f[3]=1/f[1],h[0]=.5*f[2],h[1]=.5*f[3],h[2]=e.frame.width*c[2]-.5*f[2],h[3]=e.frame.height*c[3]-.5*f[3];const g=this.renderer.renderTarget.rootRenderTarget.colorTexture;x[0]=i*a,x[1]=n*a,x[2]=g.source.width*a,x[3]=g.source.height*a,t instanceof F&&(t.source.resource=null);const T=this.renderer.renderTarget.getRenderTarget(t);this.renderer.renderTarget.bind({target:t,clear:!!o}),t instanceof F?(p[0]=t.frame.width,p[1]=t.frame.height):(p[0]=T.width,p[1]=T.height),p[2]=T.isRoot?-1:1,this._filterGlobalUniforms.update()}_findClosestFilterData(){for(let e=this._filterStackIndex-1;e>=0;e--){const t=this._filterStack[e];if(!t.skip)return t}return null}_calculateFilterArea(e,t){if(e.renderables?P(e.renderables,t):e.filterEffect.filterArea?(t.clear(),t.addRect(e.filterEffect.filterArea),t.applyMatrix(e.container.worldTransform)):e.container.getFastGlobalBounds(!0,t),e.container){const r=(e.container.renderGroup||e.container.parentRenderGroup).cacheToLocalTransform;r&&t.applyMatrix(r)}}_applyFiltersToTexture(e,t){const r=e.inputTexture,i=e.bounds,n=e.filters,a=e.firstEnabledIndex,s=e.lastEnabledIndex;if(this._globalFilterBindGroup.setResource(r.source.style,2),this._globalFilterBindGroup.setResource(e.backTexture.source,3),a===s)n[a].apply(this,r,e.outputRenderSurface,t);else{let o=e.inputTexture;const l=d.getOptimalTexture({width:i.width,height:i.height,resolution:o.source._resolution});let u=l;for(let c=a;c<s;c++){const f=n[c];if(!f.enabled)continue;f.apply(this,o,u,!0);const h=o;o=u,u=h}n[s].apply(this,o,e.outputRenderSurface,t),d.returnTexture(l)}}_calculateFilterBounds(e,t,r,i,n){const a=this.renderer,s=e.bounds,o=e.filters;let l=1/0,u=0,c=!0,f=!1,h=!1,x=!0,p=-1,g=-1;for(let T=0;T<o.length;T++){const m=o[T];if(m.enabled){if(p===-1&&(p=T),g=T,l=Math.min(l,m.resolution==="inherit"?i:m.resolution),u+=m.padding,m.antialias==="off"?c=!1:m.antialias==="inherit"&&c&&(c=r),m.clipToViewport||(x=!1),!(m.compatibleRenderers&a.type)){h=!1;break}if(m.blendRequired&&!(a.backBuffer?.useBackBuffer??!0)){z("Blend filter requires backBuffer on WebGL renderer to be enabled. Set `useBackBuffer: true` in the renderer options."),h=!1;break}h=!0,f||(f=m.blendRequired)}}if(!h){e.skip=!0;return}if(x&&s.fitBounds(0,t.width/i,0,t.height/i),s.scale(l).ceil().scale(1/l).pad((u|0)*n),!s.isPositive){e.skip=!0;return}e.antialias=c,e.resolution=l,e.blendRequired=f,e.firstEnabledIndex=p,e.lastEnabledIndex=g}_popFilterData(){return this._filterStackIndex--,this._filterStack[this._filterStackIndex]}_getPreviousFilterData(){for(let e=this._filterStackIndex-2;e>=0;e--){const t=this._filterStack[e];if(!t.skip)return t}return null}_pushFilterData(){let e=this._filterStack[this._filterStackIndex];return e||(e=this._filterStack[this._filterStackIndex]=new $),this._filterStackIndex++,e}};C.extension={type:[_.WebGLSystem,_.WebGPUSystem],name:"filter"};k.add(C,G);k.add(R);
