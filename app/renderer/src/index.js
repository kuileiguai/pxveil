/**
 * Cubism 3/4/5 entry. The stage implementation lives in ./stage.js so the
 * Cubism 2.1 entry (./legacy.js) can share it verbatim.
 */
import { extensions } from 'pixi.js'
import { Live2DModel, Live2DPlugin, MotionPriority } from 'untitled-pixi-live2d-engine/cubism'
import { createStage } from './stage.js'

extensions.add(Live2DPlugin)

export const CubismStage = createStage({ Live2DModel, MotionPriority })
