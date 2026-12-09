import React from 'react';
import { SUPPORTED_PALETTE_GATES } from '@/lib/devLabHelpers';

export const SUPPORTED_GATES = [...SUPPORTED_PALETTE_GATES];

export function GatePalette() {
  const handleDragStart = (e: React.DragEvent, gateName: string) => {
    e.dataTransfer.setData('gateName', gateName);
    e.dataTransfer.effectAllowed = 'copy';
  };

  return (
    <div className="flex flex-col h-full bg-gray-800 rounded-lg border border-gray-700">
      <div className="p-3 border-b border-gray-700 bg-gray-800/50">
        <h2 className="text-sm font-semibold text-gray-300 uppercase tracking-wider">Gate Palette</h2>
      </div>
      <div className="p-3 grid grid-cols-2 gap-1.5 overflow-y-auto">
        {SUPPORTED_GATES.map((gate) => (
          <div
            key={gate}
            draggable
            onDragStart={(e) => handleDragStart(e, gate)}
            data-gate-palette-item={gate}
            className="bg-blue-900/40 hover:bg-blue-800/60 border border-blue-700 rounded p-2 text-center text-blue-200 font-mono text-xs cursor-grab active:cursor-grabbing select-none transition-colors"
          >
            {gate.toUpperCase()}
          </div>
        ))}
        <div
          draggable
          onDragStart={(e) => handleDragStart(e, 'measure')}
          data-gate-palette-item="measure"
          className="bg-gray-700 hover:bg-gray-600 border border-gray-600 rounded p-2 text-center text-gray-200 font-mono text-xs cursor-grab active:cursor-grabbing select-none transition-colors col-span-2 mt-1"
        >
          MEASURE
        </div>
      </div>
    </div>
  );
}
