import React from 'react';

const SUPPORTED_GATES = ['h', 'x', 'y', 'z', 's', 't', 'rx', 'ry', 'rz', 'cx', 'swap'];

export function GatePalette() {
  const handleDragStart = (e: React.DragEvent, gateName: string) => {
    e.dataTransfer.setData('gateName', gateName);
    e.dataTransfer.effectAllowed = 'copy';
  };

  return (
    <div className="gate-palette flex flex-col h-full bg-slate-50 rounded-lg border border-slate-200">
      <div className="p-3 border-b border-slate-200 bg-slate-50/50">
        <h2 className="text-sm font-semibold text-slate-700 uppercase tracking-wider">Gate Palette</h2>
      </div>
      <div className="p-4 grid grid-cols-2 gap-2 overflow-y-auto">
        {SUPPORTED_GATES.map(gate => (
          <div
            key={gate}
            data-family={gate.startsWith('r') ? 'rotation' : ['cx', 'swap'].includes(gate) ? 'multi' : 'single'}
            draggable
            onDragStart={(e) => handleDragStart(e, gate)}
            className="bg-blue-900/40 hover:bg-blue-800/60 border border-blue-700 rounded p-2 text-center text-blue-200 font-mono text-sm cursor-grab active:cursor-grabbing select-none transition-colors"
          >
            {gate.toUpperCase()}
          </div>
        ))}
        <div
          draggable
          onDragStart={(e) => handleDragStart(e, 'measure')}
          data-family="measurement"
          className="bg-slate-100 hover:bg-gray-600 border border-slate-300 rounded p-2 text-center text-slate-700 font-mono text-sm cursor-grab active:cursor-grabbing select-none transition-colors col-span-2 mt-2"
        >
          MEASURE
        </div>
      </div>
    </div>
  );
}
