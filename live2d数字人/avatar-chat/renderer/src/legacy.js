/**
 * Cubism 2.1 entry (.moc / .mtn models such as Rem).
 *
 * The legacy engine checks `window.Live2D` at module evaluation time, so the
 * page must load /assets/core/live2d.min.js *before* importing this file.
 */
import { extensions } from 'pixi.js'
import {
  Live2DModel,
  Live2DPlugin,
  MotionPriority,
} from 'untitled-pixi-live2d-engine/cubism-legacy'
import { createStage } from './stage.js'

extensions.add(Live2DPlugin)

export const CubismStage = createStage({ Live2DModel, MotionPriority })
