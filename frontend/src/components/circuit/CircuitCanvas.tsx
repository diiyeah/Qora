import React, { useState } from 'react';
import { CircuitSchema } from '@/lib/apiClient';

interface CircuitCanvasProps {
  circuit: CircuitSchema;
  onCircuitChange: (newCircuit: CircuitSchema) => void;
}

const LAYER_WIDTH = 60;
const QUBIT_HEIGHT = 60;
const PADDING = 40;
const WIRE_LABEL_GUTTER = 64;

export function CircuitCanvas({ circuit, onCircuitChange }: CircuitCanvasProps) {
  const [dragHover, setDragHover] = useState<{ layer: number; qubit: number } | null>(null);

  const [pendingRotation, setPendingRotation] = useState<{ name: string; layer: number; qubit: number } | null>(null);
  const [pendingPair, setPendingPair] = useState<{ name: string; layer: number; qubit: number } | null>(null);
  const [targetQubit, setTargetQubit] = useState(0);
  const [rotationAngle, setRotationAngle] = useState('1.5707963267948966');
  const [angleError, setAngleError] = useState('');
  const [gateEdit, setGateEdit] = useState<{
    gate: CircuitSchema['gates'][number];
    layer: number;
    qubits: number[];
  } | null>(null);

  const addRotation = (event: React.FormEvent) => {
    event.preventDefault();
    const angle = Number(rotationAngle);
    if (!rotationAngle.trim() || !Number.isFinite(angle)) {
      setAngleError('Enter a finite angle in radians.');
      return;
    }
    if (!pendingRotation) return;
    const { name, layer, qubit } = pendingRotation;
    if (qubit >= circuit.num_qubits) return;
    placeGate(name, layer, [qubit], [angle]);
    setPendingRotation(null);
  };

  const numLayers = Math.max(
    8,
    ...circuit.gates.map((g) => g.layer || 0),
    ...circuit.measurements.map((m) => circuit.gates.length + 1)
  ) + 2;

  const handleDragOver = (e: React.DragEvent, layer: number, qubit: number) => {
    e.preventDefault();
    setDragHover({ layer, qubit });
  };

  const handleDragLeave = () => {
    setDragHover(null);
  };

  const handleDrop = (e: React.DragEvent, layer: number, qubit: number) => {
    e.preventDefault();
    setDragHover(null);
    
    const gateName = e.dataTransfer.getData('gateName');
    if (!gateName) return;
    setGateEdit(null);

    if (gateName === 'measure') {
      const newCircuit = { ...circuit };
      // Remove existing measurement for this qubit if any
      newCircuit.measurements = newCircuit.measurements.filter(m => m.qubit !== qubit);
      newCircuit.measurements.push({ qubit, clbit: qubit });
      onCircuitChange(newCircuit);
      return;
    }

    setPendingPair(null);
    setPendingRotation(null);
    if (['rx', 'ry', 'rz'].includes(gateName)) {
      setRotationAngle(String(Math.PI / 2));
      setAngleError('');
      setPendingRotation({ name: gateName, layer, qubit });
      return;
    }

    if (gateName === 'cx' || gateName === 'swap') {
      setTargetQubit((qubit + 1) % circuit.num_qubits);
      setPendingPair({ name: gateName, layer, qubit });
      return;
    }

    placeGate(gateName, layer, [qubit]);
  };

  const placeGate = (name: string, layer: number, qubits: number[], params?: number[]) => {
    onCircuitChange({
      ...circuit,
      gates: [
        ...circuit.gates.filter(g => !(g.layer === layer && g.qubits.includes(qubits[0]))),
        { name, layer, qubits, ...(params ? { params } : {}) },
      ],
    });
  };

  const handleGateClick = (gateIndex: number) => {
    const gate = circuit.gates[gateIndex];
    setPendingRotation(null);
    setPendingPair(null);
    setGateEdit({ gate, layer: gate.layer ?? 0, qubits: [...gate.qubits] });
  };

  const editingGate = gateEdit && circuit.gates.includes(gateEdit.gate) ? gateEdit : null;
  const duplicateQubit = editingGate && new Set(editingGate.qubits).size !== editingGate.qubits.length;
  const missingQubit = editingGate?.qubits.some(qubit => qubit >= circuit.num_qubits);
  const occupied = editingGate && circuit.gates.some(gate =>
    gate !== editingGate.gate && (gate.layer ?? 0) === editingGate.layer
    && gate.qubits.some(qubit => editingGate.qubits.includes(qubit))
  );

  const moveGate = (event: React.FormEvent) => {
    event.preventDefault();
    if (!editingGate || duplicateQubit || missingQubit || occupied) return;
    const gates = circuit.gates.map(gate => gate === editingGate.gate
      ? { ...gate, layer: editingGate.layer, qubits: editingGate.qubits }
      : gate);
    gates.sort((a, b) => (a.layer ?? 0) - (b.layer ?? 0));
    onCircuitChange({ ...circuit, gates });
    setGateEdit(null);
  };

  const deleteGate = () => {
    if (!editingGate) return;
    onCircuitChange({ ...circuit, gates: circuit.gates.filter(gate => gate !== editingGate.gate) });
    setGateEdit(null);
  };

  const handleMeasurementClick = (mIndex: number) => {
    if (window.confirm("Delete this measurement?")) {
      const newCircuit = { ...circuit };
      newCircuit.measurements.splice(mIndex, 1);
      onCircuitChange(newCircuit);
    }
  };

  const validTarget = pendingPair !== null && pendingPair.qubit < circuit.num_qubits
    && targetQubit < circuit.num_qubits && targetQubit !== pendingPair.qubit;

  const addPair = (event: React.FormEvent) => {
    event.preventDefault();
    if (!pendingPair || !validTarget) return;
    placeGate(pendingPair.name, pendingPair.layer, [pendingPair.qubit, targetQubit]);
    setPendingPair(null);
  };

  const svgWidth = WIRE_LABEL_GUTTER + PADDING + numLayers * LAYER_WIDTH;
  const svgHeight = PADDING * 2 + Math.max(circuit.num_qubits, circuit.num_clbits) * QUBIT_HEIGHT;

  return (
    <div className="w-full h-full overflow-auto bg-white border border-slate-200 rounded-lg relative" role="region" aria-label="Circuit Canvas">
      {pendingRotation && (
        <form onSubmit={addRotation} className="rotation-settings" aria-label="Rotation gate settings"
          onKeyDown={event => { if (event.key === 'Escape') setPendingRotation(null); }}>
          <strong>{pendingRotation.name.toUpperCase()} on q[{pendingRotation.qubit}]</strong>
          <label htmlFor="rotation-angle">Angle in radians</label>
          <input id="rotation-angle" autoFocus type="number" step="any" value={rotationAngle}
            onChange={event => { setRotationAngle(event.target.value); setAngleError(''); }}
            aria-invalid={!!angleError} aria-describedby={angleError ? 'rotation-angle-error' : undefined} />
          <div className="flex gap-2 flex-wrap">
            <button type="button" className="btn-secondary" onClick={() => setRotationAngle(String(Math.PI / 2))}>π/2</button>
            <button type="button" className="btn-secondary" onClick={() => setRotationAngle(String(Math.PI))}>π</button>
            <button type="submit" className="btn-primary">Add gate</button>
            <button type="button" className="btn-secondary" onClick={() => setPendingRotation(null)}>Cancel</button>
          </div>
          {angleError && <p id="rotation-angle-error" role="alert" className="text-error">{angleError}</p>}
        </form>
      )}
      {pendingPair && (
        <form onSubmit={addPair} className="rotation-settings" aria-label="Two-qubit gate settings"
          onKeyDown={event => { if (event.key === 'Escape') setPendingPair(null); }}>
          <strong>{pendingPair.name.toUpperCase()} on q[{pendingPair.qubit}]</strong>
          {circuit.num_qubits < 2 ? (
            <p>Add a second qubit to place this gate.</p>
          ) : (
            <>
              <label htmlFor="gate-target">{pendingPair.name === 'cx' ? 'Target qubit' : 'Swap with qubit'}</label>
              <select id="gate-target" autoFocus value={validTarget ? targetQubit : ''}
                className="w-full border border-borders bg-white p-2"
                onChange={event => setTargetQubit(Number(event.target.value))}>
                {!validTarget && <option value="" disabled>Select a qubit</option>}
                {Array.from({ length: circuit.num_qubits }, (_, index) => (
                  index !== pendingPair.qubit && <option key={index} value={index}>q[{index}]</option>
                ))}
              </select>
            </>
          )}
          <div className="flex gap-2 flex-wrap">
            <button type="submit" className="btn-primary" disabled={!validTarget}>Add gate</button>
            <button type="button" className="btn-secondary" onClick={() => setPendingPair(null)}>Cancel</button>
          </div>
        </form>
      )}
      {editingGate && (
        <form className="rotation-settings" onSubmit={moveGate} aria-label="Edit gate"
          onKeyDown={event => { if (event.key === 'Escape') setGateEdit(null); }}>
          <strong>Edit {editingGate.gate.name.toUpperCase()}</strong>
          <div className="flex flex-wrap gap-3">
            <label className="grid gap-1">
              Column
              <select autoFocus className="border border-borders bg-white p-2" value={editingGate.layer}
                onChange={event => setGateEdit({ ...editingGate, layer: Number(event.target.value) })}>
                {Array.from({ length: numLayers }, (_, layer) => (
                  <option key={layer} value={layer}>{layer + 1}</option>
                ))}
              </select>
            </label>
            {editingGate.qubits.map((qubit, index) => (
              <label key={index} className="grid gap-1">
                {editingGate.gate.name === 'cx' ? (index === 0 ? 'Control' : 'Target')
                  : editingGate.qubits.length === 1 ? 'Qubit' : `Qubit ${index + 1}`}
                <select className="border border-borders bg-white p-2" value={qubit}
                  onChange={event => {
                    const nextQubit = Number(event.target.value);
                    setGateEdit({
                      ...editingGate,
                      qubits: editingGate.qubits.map((value, slot) => slot === index ? nextQubit : value),
                    });
                  }}>
                  {qubit >= circuit.num_qubits && <option value={qubit} disabled>Unavailable</option>}
                  {Array.from({ length: circuit.num_qubits }, (_, wire) => (
                    <option key={wire} value={wire}>q[{wire}]</option>
                  ))}
                </select>
              </label>
            ))}
          </div>
          {duplicateQubit && <p role="status">Choose a different wire for each qubit.</p>}
          {missingQubit && <p role="status">Choose an available qubit.</p>}
          {occupied && <p role="status">That position is occupied. Choose another column or qubit.</p>}
          <div className="flex flex-wrap gap-2">
            <button type="submit" className="btn-primary" disabled={!!(duplicateQubit || missingQubit || occupied)}>Move gate</button>
            <button type="button" className="btn-secondary text-error" onClick={deleteGate}>Delete gate</button>
            <button type="button" className="btn-secondary" onClick={() => setGateEdit(null)}>Cancel</button>
          </div>
        </form>
      )}
      <svg width={svgWidth} height={svgHeight} className="min-w-full min-h-full" role="img" aria-label="Interactive Quantum Circuit Schema">
        {/* Wires */}
        {Array.from({ length: circuit.num_qubits }).map((_, qIdx) => {
          const y = PADDING + qIdx * QUBIT_HEIGHT;
          return (
            <g key={`wire-q-${qIdx}`}>
              <line x1={WIRE_LABEL_GUTTER} y1={y} x2={svgWidth - PADDING} y2={y} stroke="#a0a5b3" strokeWidth="2" />
              <text x={WIRE_LABEL_GUTTER - 10} y={y + 5} fill="#636b7c" fontSize="14" textAnchor="end" fontFamily="monospace" aria-hidden="true">
                q[{qIdx}]
              </text>
            </g>
          );
        })}
        {Array.from({ length: circuit.num_clbits }).map((_, cIdx) => {
          const y = PADDING + circuit.num_qubits * QUBIT_HEIGHT + cIdx * QUBIT_HEIGHT;
          return (
            <g key={`wire-c-${cIdx}`}>
              <line x1={WIRE_LABEL_GUTTER} y1={y - 2} x2={svgWidth - PADDING} y2={y - 2} stroke="#8b91a0" strokeWidth="1" />
              <line x1={WIRE_LABEL_GUTTER} y1={y + 2} x2={svgWidth - PADDING} y2={y + 2} stroke="#8b91a0" strokeWidth="1" />
              <text x={WIRE_LABEL_GUTTER - 10} y={y + 5} fill="#636b7c" fontSize="14" textAnchor="end" fontFamily="monospace" aria-hidden="true">
                c[{cIdx}]
              </text>
            </g>
          );
        })}

        {/* Drop zones for grid mapping */}
        {Array.from({ length: circuit.num_qubits }).map((_, qIdx) => (
          Array.from({ length: numLayers }).map((_, lIdx) => {
            const cx = WIRE_LABEL_GUTTER + lIdx * LAYER_WIDTH + LAYER_WIDTH / 2;
            const cy = PADDING + qIdx * QUBIT_HEIGHT;
            const isHover = dragHover?.layer === lIdx && dragHover?.qubit === qIdx;
            
            return (
              <rect
                key={`drop-${qIdx}-${lIdx}`}
                x={cx - LAYER_WIDTH / 2}
                y={cy - QUBIT_HEIGHT / 2}
                width={LAYER_WIDTH}
                height={QUBIT_HEIGHT}
                fill={isHover ? "rgba(59, 130, 246, 0.2)" : "transparent"}
                onDragOver={(e) => handleDragOver(e, lIdx, qIdx)}
                onDragLeave={handleDragLeave}
                onDrop={(e) => handleDrop(e, lIdx, qIdx)}
                role="button"
                aria-label={`Drop zone at layer ${lIdx}, qubit ${qIdx}`}
                tabIndex={0}
              />
            );
          })
        ))}

        {/* Gates */}
        {circuit.gates.map((gate, idx) => {
          const cx = WIRE_LABEL_GUTTER + (gate.layer || 0) * LAYER_WIDTH + LAYER_WIDTH / 2;
          const qMain = gate.qubits[0];
          const cy = PADDING + qMain * QUBIT_HEIGHT;
          
          let gateVisual = null;
          
          if (gate.name === 'cx') {
            const targetQ = gate.qubits[1];
            const tCy = PADDING + targetQ * QUBIT_HEIGHT;
            gateVisual = (
              <g 
                onClick={() => handleGateClick(idx)} 
                className="cursor-pointer"
                role="button"
                aria-label={`CX gate connecting qubit ${qMain} and target ${targetQ}`}
                tabIndex={0}
                onKeyDown={event => {
                  if (event.key !== 'Enter' && event.key !== ' ') return;
                  event.preventDefault();
                  handleGateClick(idx);
                }}
              >
                <line x1={cx} y1={cy} x2={cx} y2={tCy} stroke="#6f55b2" strokeWidth="2" />
                <circle cx={cx} cy={cy} r="6" fill="#6f55b2" />
                <circle cx={cx} cy={tCy} r="12" fill="#e8def8" stroke="#6f55b2" strokeWidth="2" />
                <line x1={cx - 8} y1={tCy} x2={cx + 8} y2={tCy} stroke="#6f55b2" strokeWidth="2" />
                <line x1={cx} y1={tCy - 8} x2={cx} y2={tCy + 8} stroke="#6f55b2" strokeWidth="2" />
              </g>
            );
          } else {
            gateVisual = (
              <g 
                onClick={() => handleGateClick(idx)} 
                className="cursor-pointer"
                role="button"
                aria-label={`${gate.name.toUpperCase()} gate on qubit ${qMain}`}
                tabIndex={0}
                onKeyDown={event => {
                  if (event.key !== 'Enter' && event.key !== ' ') return;
                  event.preventDefault();
                  handleGateClick(idx);
                }}
              >
                <rect x={cx - 20} y={cy - 20} width="40" height="40" fill="#e8def8" stroke="#6f55b2" strokeWidth="2" rx="4" />
                <text x={cx} y={cy + 5} fill="#343048" fontSize="16" textAnchor="middle" fontFamily="monospace" aria-hidden="true">
                  {gate.name.toUpperCase()}
                </text>
                {gate.params && (
                  <text x={cx} y={cy + 30} fill="#636b7c" fontSize="10" textAnchor="middle" aria-hidden="true">
                    ({gate.params.map(p => p.toFixed(2)).join(',')})
                  </text>
                )}
              </g>
            );
          }
          
          return <g key={`gate-${idx}`}>{gateVisual}</g>;
        })}

        {/* Measurements */}
        {circuit.measurements.map((m, idx) => {
          const lIdx = numLayers - 2; // Arbitrary placing at the end for simplicity
          const cx = WIRE_LABEL_GUTTER + lIdx * LAYER_WIDTH + LAYER_WIDTH / 2;
          const cyQ = PADDING + m.qubit * QUBIT_HEIGHT;
          const cyC = PADDING + circuit.num_qubits * QUBIT_HEIGHT + m.clbit * QUBIT_HEIGHT;
          
          return (
            <g 
              key={`meas-${idx}`} 
              onClick={() => handleMeasurementClick(idx)} 
              className="cursor-pointer"
              role="button"
              aria-label={`Measurement on qubit ${m.qubit} to classical bit ${m.clbit}`}
              tabIndex={0}
              onKeyDown={(e) => e.key === 'Enter' && handleMeasurementClick(idx)}
            >
              <line x1={cx} y1={cyQ} x2={cx} y2={cyC} stroke="#636b7c" strokeWidth="2" strokeDasharray="4 4" />
              <rect x={cx - 15} y={cyQ - 15} width="30" height="30" fill="#f2e5ee" stroke="#636b7c" strokeWidth="2" rx="2" />
              <path d={`M ${cx - 10} ${cyQ + 5} Q ${cx} ${cyQ - 10} ${cx + 10} ${cyQ + 5}`} fill="none" stroke="#636b7c" strokeWidth="2" />
              <line x1={cx} y1={cyQ + 5} x2={cx + 5} y2={cyQ - 5} stroke="#636b7c" strokeWidth="2" />
            </g>
          );
        })}
      </svg>
    </div>
  );
}
