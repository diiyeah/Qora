"use client";

import React, { useState, useEffect } from 'react';
import Link from 'next/link';
import { CodeEditor } from '@/components/CodeEditor';
import { ResultsPanel } from '@/components/ResultsPanel';
import { CircuitBuilder } from '@/components/circuit/CircuitBuilder';
import { QuantumTutorPanel } from '@/components/QuantumTutorPanel';
import { Histogram } from '@/components/Charts';
import { QuantumAPI, SimulateResponse, CircuitSchema } from '@/lib/apiClient';
import {
  AdaptiveAPI,
  AttemptSubmissionResponse,
  getStoredToken,
  normalizeCircuitForBackend,
  SESSION_STORAGE_KEYS,
  TaskSpecSummary,
} from '@/lib/adaptiveClient';
import {
  CircuitHistoryState,
  computeDistributionTvd,
  pushCircuitHistory,
  redoCircuitHistory,
  undoCircuitHistory,
} from '@/lib/devLabHelpers';

interface SavedWorkspaceItem {
  id: string;
  name: string;
  learner_id?: string | null;
  circuit_schema?: CircuitSchema;
  schema?: CircuitSchema;
  code: string;
  selected_backend?: string;
  selectedBackend?: string;
  created_at?: string;
}

export default function DevelopmentMode() {
  const [activeTab, setActiveTab] = useState<'builder' | 'code'>('builder');
  
  const [schema, setSchema] = useState<CircuitSchema>({
    num_qubits: 2,
    num_clbits: 2,
    gates: [],
    measurements: []
  });
  
  // Undo/Redo state (atomic history array + index)
  const [historyState, setHistoryState] = useState<CircuitHistoryState>({
    history: [schema],
    index: 0,
  });

  const updateSchemaWithHistory = React.useCallback((newSchema: CircuitSchema) => {
    setHistoryState((prev) => {
      const next = pushCircuitHistory(prev, newSchema);
      setSchema(next.history[next.index]);
      return next;
    });
  }, []);

  const handleUndo = React.useCallback(() => {
    setHistoryState((prev) => {
      const next = undoCircuitHistory(prev);
      setSchema(next.history[next.index]);
      return next;
    });
  }, []);

  const handleRedo = React.useCallback(() => {
    setHistoryState((prev) => {
      const next = redoCircuitHistory(prev);
      setSchema(next.history[next.index]);
      return next;
    });
  }, []);
  
  const [code, setCode] = useState<string | undefined>("# Welcome to Quantum Lab\n# Write your circuit code here\n\ncircuit = QuantumCircuit(2, 2)");
  
  const [results, setResults] = useState<SimulateResponse | null>(null);
  const [compareResults, setCompareResults] = useState<SimulateResponse | null>(null);
  const [compareError, setCompareError] = useState<string | null>(null);
  const [exportedQasm, setExportedQasm] = useState<string | null>(null);

  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  
  const [codeErrorLine, setCodeErrorLine] = useState<number | null>(null);
  const [codeErrorMessage, setCodeErrorMessage] = useState<string | null>(null);

  // Week 7 & 8 Additions
  const [backends, setBackends] = useState<Array<{ id: string; name: string; available?: boolean; unavailable_reason?: string; [key: string]: unknown }>>([]);
  const [selectedBackend, setSelectedBackend] = useState('aer_simulator');
  const [compareBackend, setCompareBackend] = useState('');
  const [useNoise, setUseNoise] = useState(false);
  const [workspaceName, setWorkspaceName] = useState('My Workspace');
  const [workspaces, setWorkspaces] = useState<SavedWorkspaceItem[]>([]);
  const [workspacesLoading, setWorkspacesLoading] = useState(false);
  const [workspacesError, setWorkspacesError] = useState<string | null>(null);
  const [workspaceStatus, setWorkspaceStatus] = useState<string | null>(null);

  // Phase 3 Unified Learning Context
  const [activeTask, setActiveTask] = useState<TaskSpecSummary | null>(null);
  const [activeLearnerId, setActiveLearnerId] = useState<string>('');
  const [learningEval, setLearningEval] = useState<AttemptSubmissionResponse | null>(null);

  const fetchWorkspaces = React.useCallback(async (learnerOverride?: string) => {
    setWorkspacesLoading(true);
    setWorkspacesError(null);
    try {
      const token = getStoredToken();
      const targetLearner = learnerOverride ?? activeLearnerId;
      const qs = targetLearner ? `?learner_id=${encodeURIComponent(targetLearner)}` : '';
      const res = await fetch(`/api/workspaces${qs}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : undefined,
        cache: 'no-store',
      });
      const data = await res.json();
      if (!res.ok) {
        setWorkspacesError(data?.error?.message || `Unable to load workspaces (${res.status}).`);
        setWorkspaces([]);
      } else {
        setWorkspaces(Array.isArray(data.workspaces) ? data.workspaces : []);
      }
    } catch (err: unknown) {
      setWorkspacesError(err instanceof Error ? err.message : 'Failed to load workspaces.');
    } finally {
      setWorkspacesLoading(false);
    }
  }, [activeLearnerId]);

  useEffect(() => {
    const token = getStoredToken();
    fetch('/api/backends', { headers: token ? { Authorization: `Bearer ${token}` } : undefined })
      .then(res => res.json())
      .then(data => setBackends(data.backends || []))
      .catch(console.error);

    let initialLearner = '';
    if (typeof window !== 'undefined') {
      const storedLearner = localStorage.getItem(SESSION_STORAGE_KEYS.learnerId);
      if (storedLearner) {
        initialLearner = storedLearner;
        setActiveLearnerId(storedLearner);
      }
      const params = new URLSearchParams(window.location.search);
      const taskId = params.get('taskId');
      if (taskId) {
        AdaptiveAPI.getTask(taskId)
          .then((task) => {
            setActiveTask(task);
            if (task.starter_circuit) {
              setSchema(task.starter_circuit);
              setHistoryState({ history: [task.starter_circuit], index: 0 });
            }
            if (task.starter_code) {
              setCode(task.starter_code);
            }
          })
          .catch(() => {
            // Task unavailable if backend is offline
          });
      }
    }
    fetchWorkspaces(initialLearner);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Keyboard shortcuts for Undo (Ctrl+Z) and Redo (Ctrl+Y / Ctrl+Shift+Z) in Builder mode
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (activeTab !== 'builder') return;
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z' && !e.shiftKey) {
        e.preventDefault();
        handleUndo();
      } else if (
        (e.ctrlKey || e.metaKey) &&
        (e.key.toLowerCase() === 'y' || (e.shiftKey && e.key.toLowerCase() === 'z'))
      ) {
        e.preventDefault();
        handleRedo();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [activeTab, handleUndo, handleRedo]);

  const handleTabChange = async (newTab: 'builder' | 'code') => {
    if (newTab === activeTab) return;
    setIsLoading(true);
    setError(null);
    setCodeErrorLine(null);
    setCodeErrorMessage(null);
    try {
      if (newTab === 'code') {
        const res = await QuantumAPI.convert(schema, 'code');
        setCode(res.converted);
      } else {
        if (code) {
          const res = await QuantumAPI.convert(code, 'schema');
          if (res.converted) {
            updateSchemaWithHistory(normalizeCircuitForBackend(res.converted) as CircuitSchema);
          }
        }
      }
      setActiveTab(newTab);
    } catch (err: unknown) {
      const failure = err as { response?: { data?: { error?: { type?: string; line?: number; message?: string } } } };
      const e = failure.response?.data?.error || err as { type?: string; line?: number; message?: string };
      if (e.type === 'syntax' && e.line) {
        setCodeErrorLine(e.line);
        setCodeErrorMessage(e.message || 'Syntax error');
        setError("Syntax error in your code. Please fix it before switching to the builder.");
      } else {
        setError(e.message || "Failed to sync");
      }
    } finally {
      setIsLoading(false);
    }
  };

  const handleExportQASM = async () => {
    setIsLoading(true);
    setError(null);
    try {
      const source = activeTab === 'builder' ? normalizeCircuitForBackend(schema) : code;
      if (!source) {
        setError('No circuit or code available to export.');
        return;
      }
      const res = await QuantumAPI.convert(source, 'qasm');
      setExportedQasm(res.converted);
      const blob = new Blob([res.converted], { type: 'text/plain' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'circuit.qasm';
      a.click();
      URL.revokeObjectURL(url);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to export QASM");
    } finally {
      setIsLoading(false);
    }
  };

  const handleSaveWorkspace = async () => {
    setIsLoading(true);
    setWorkspaceStatus(null);
    setWorkspacesError(null);
    try {
      const token = getStoredToken();
      const res = await fetch('/api/workspaces', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({
          name: workspaceName.trim() || 'Untitled Workspace',
          learner_id: activeLearnerId || null,
          circuit_schema: normalizeCircuitForBackend(schema),
          code: code || '',
          selected_backend: selectedBackend,
        }),
      });
      const body = await res.json();
      if (!res.ok) {
        setWorkspacesError(body?.error?.message || `Failed to save workspace (${res.status}).`);
      } else {
        setWorkspaceStatus(`Saved "${workspaceName.trim() || 'Untitled Workspace'}"`);
        await fetchWorkspaces(activeLearnerId || undefined);
      }
    } catch (err: unknown) {
      setWorkspacesError(err instanceof Error ? err.message : 'Failed to save workspace');
    } finally {
      setIsLoading(false);
    }
  };

  const handleLoadWorkspace = (ws: SavedWorkspaceItem) => {
    const loadedSchema = ws.circuit_schema || ws.schema;
    if (loadedSchema && typeof loadedSchema.num_qubits === 'number') {
      updateSchemaWithHistory(loadedSchema);
    }
    if (typeof ws.code === 'string') {
      setCode(ws.code);
    }
    const backendId = ws.selected_backend || ws.selectedBackend;
    if (backendId) {
      setSelectedBackend(backendId);
    }
    setWorkspaceName(ws.name || 'Loaded Workspace');
    setWorkspaceStatus(`Loaded "${ws.name}"`);
    setError(null);
  };

  const handleApplyVerifiedRepair = (
    repairedCircuit: CircuitSchema,
    repairedCode?: string | null
  ) => {
    updateSchemaWithHistory(repairedCircuit);
    if (typeof repairedCode === 'string') {
      setCode(repairedCode);
    }
    setWorkspaceStatus('Applied verified circuit repair.');
  };

  const handleSubmitLearningChallenge = async () => {
    if (!activeTask || !activeLearnerId) return;
    setIsLoading(true);
    setError(null);
    try {
      const result = await AdaptiveAPI.submitAttempt(activeLearnerId, {
        task_id: activeTask.task_id,
        submission_type: activeTab === 'code' ? 'code' : 'circuit',
        circuit: activeTab === 'builder' ? normalizeCircuitForBackend(schema, activeTask.task_id) : undefined,
        code: activeTab === 'code' ? (code || '') : undefined,
        hints_used: 0,
        duration_seconds: 30,
      });
      setLearningEval(result);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to evaluate learning challenge.');
    } finally {
      setIsLoading(false);
    }
  };

  const handleRun = async () => {
    if (
      selectedBackend === 'qbraid_cloud' &&
      !window.confirm('Submit this circuit to the configured qBraid cloud device? The job may use account credits.')
    ) {
      return;
    }
    setIsLoading(true);
    setError(null);
    setCompareError(null);
    setCodeErrorLine(null);
    setCodeErrorMessage(null);
    try {
      let runCircuit = schema;
      if (activeTab === 'code') {
        const converted = await QuantumAPI.convert(code || '', 'schema');
        const circuit = normalizeCircuitForBackend(converted.converted);
        if (!circuit) throw new Error('The code did not produce a valid quantum circuit.');
        runCircuit = circuit as CircuitSchema;
        updateSchemaWithHistory(runCircuit);
      }
      const simPayload = {
        circuit: normalizeCircuitForBackend(runCircuit) as CircuitSchema,
        backend: selectedBackend,
        shots: 1024,
        noise: selectedBackend !== 'qbraid_cloud' && useNoise ? { type: 'depolarizing', rate: 0.01 } : undefined,
        confirm_cloud_submission: selectedBackend === 'qbraid_cloud',
      };
      const res1 = await QuantumAPI.simulate(simPayload);
      setResults(res1);

      if (compareBackend) {
        try {
          const res2 = await QuantumAPI.simulate({
            ...simPayload,
            backend: compareBackend,
          });
          setCompareResults(res2);
        } catch (cmpErr: unknown) {
          setCompareResults(null);
          const e = cmpErr as { response?: { data?: { error?: { message?: string } } }; message?: string };
          const msg =
            e?.response?.data?.error?.message ||
            e?.message ||
            `Backend '${compareBackend}' is unavailable for comparison.`;
          setCompareError(msg);
        }
      } else {
        setCompareResults(null);
      }
    } catch (err: unknown) {
      const e = err as { response?: { data?: { error?: { message?: string; type?: string; line?: number } } }; message?: string };
      const codeError = e?.response?.data?.error;
      if (codeError?.type === 'syntax' && codeError.line) {
        setCodeErrorLine(codeError.line);
        setCodeErrorMessage(codeError.message || 'Syntax error');
      }
      setError(
        e?.response?.data?.error?.message || e?.message || 'Failed to run simulation'
      );
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="h-screen bg-background text-textMain flex flex-col font-sans overflow-hidden">
      {/* Top Navigation Bar */}
      <header className="h-14 border-b border-borders bg-panels flex items-center justify-between px-4 shrink-0">
        <div className="flex items-center gap-6">
          <h1 className="text-lg font-bold text-primary tracking-wide">QORA</h1>
          <div className="flex gap-2">
            <span className="text-sm px-3 py-1 bg-borders rounded text-textMain">🧪 Development Lab</span>
            <Link href="/learning" className="text-sm px-3 py-1 hover:bg-borders rounded text-muted cursor-pointer transition-colors">📚 Learning</Link>
          </div>
        </div>
        
        <div className="flex flex-wrap items-center gap-2.5">
          {/* Status System */}
          <div className="flex items-center gap-1.5 text-xs">
            <span className={`w-2 h-2 rounded-full ${isLoading ? 'bg-warning animate-pulse' : 'bg-success'}`}></span>
            <span className={isLoading ? 'text-warning' : 'text-success'}>{isLoading ? 'Running...' : 'Ready'}</span>
          </div>

          <button
            type="button"
            onClick={handleUndo}
            disabled={historyState.index <= 0}
            title="Undo (Ctrl+Z)"
            className="btn-secondary text-xs py-1 px-2.5 disabled:opacity-40"
          >
            Undo
          </button>
          <button
            type="button"
            onClick={handleRedo}
            disabled={historyState.index >= historyState.history.length - 1}
            title="Redo (Ctrl+Y)"
            className="btn-secondary text-xs py-1 px-2.5 disabled:opacity-40"
          >
            Redo
          </button>

          <button
            type="button"
            onClick={() => setUseNoise((n) => !n)}
            aria-pressed={useNoise}
            className={`text-xs px-2.5 py-1 rounded border transition-colors ${
              useNoise
                ? 'bg-warning/20 text-warning border-warning/50'
                : 'bg-background text-muted border-borders hover:text-textMain'
            }`}
          >
            {useNoise ? 'Noise: ON (1%)' : 'Noise: OFF'}
          </button>

          <button onClick={handleExportQASM} disabled={isLoading} className="btn-secondary text-xs py-1 px-2.5">
            Export QASM
          </button>

          <button onClick={handleRun} disabled={isLoading} className="btn-primary flex items-center gap-1.5 text-xs py-1.5 px-3">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor"><path d="M8 5v14l11-7z"/></svg>
            Run
          </button>
          <button onClick={handleSaveWorkspace} className="btn-secondary text-xs py-1 px-2.5">Save</button>
          
          <div className="h-5 w-px bg-borders mx-1"></div>
          
          <select 
            aria-label="Primary Backend"
            value={selectedBackend} 
            onChange={e => setSelectedBackend(e.target.value)}
            className="bg-background text-xs border border-borders rounded px-2 py-1 outline-none focus:border-primary"
          >
            {backends.map(b => (
              <option key={b.id} value={b.id} disabled={!b.available} title={b.unavailable_reason}>
                {b.name}{b.available ? '' : ' (unavailable)'}
              </option>
            ))}
          </select>

          <select
            aria-label="Compare Backend"
            value={compareBackend}
            onChange={(e) => {
              setCompareBackend(e.target.value);
              setCompareResults(null);
              setCompareError(null);
            }}
            className="bg-background text-xs border border-borders rounded px-2 py-1 outline-none focus:border-primary text-muted"
          >
            <option value="">Compare: None</option>
            {backends
              .filter((b) => b.available && b.id !== selectedBackend && b.id !== 'qbraid_cloud')
              .map((b) => (
                <option key={b.id} value={b.id}>
                  vs {b.name}
                </option>
              ))}
          </select>
        </div>
      </header>

      {selectedBackend === 'qbraid_cloud' && (
        <p role="note" className="border-b border-amber-500/30 bg-amber-500/10 px-4 py-2 text-xs text-amber-100">
          Cloud runs submit to the configured qBraid QPU and may use account credits. Local noise controls do not apply; remote statevectors are unavailable.
        </p>
      )}
      
      {/* 3-Pane Main Content */}
      <div className="flex-1 flex overflow-hidden">
        
        {/* Left Pane: Saved Workspaces Drawer */}
        <div className="w-64 border-r border-borders bg-panels flex flex-col shrink-0">
          <div className="p-3 flex items-center justify-between border-b border-borders">
            <span className="text-xs font-semibold text-muted uppercase tracking-wider">Workspaces</span>
            <button
              type="button"
              onClick={() => fetchWorkspaces()}
              disabled={workspacesLoading}
              className="text-[11px] text-primary hover:underline disabled:opacity-50"
            >
              {workspacesLoading ? 'Loading...' : 'Refresh'}
            </button>
          </div>
          <div className="p-2.5 border-b border-borders space-y-2">
            <input
              type="text"
              aria-label="Workspace Name"
              value={workspaceName}
              onChange={(e) => setWorkspaceName(e.target.value)}
              placeholder="Workspace name"
              className="w-full bg-background border border-borders rounded px-2 py-1 text-xs text-textMain focus:outline-none focus:border-primary"
            />
            {workspaceStatus && (
              <div className="text-[11px] text-success">{workspaceStatus}</div>
            )}
            {workspacesError && (
              <div className="text-[11px] text-error">{workspacesError}</div>
            )}
          </div>
          <div className="flex-1 overflow-y-auto p-2 space-y-1.5">
            {workspacesLoading && workspaces.length === 0 ? (
              <div className="text-xs text-muted p-2">Loading saved workspaces...</div>
            ) : workspaces.length === 0 ? (
              <div className="text-xs text-muted p-2">
                No saved workspaces yet. Click Save to persist the active circuit.
              </div>
            ) : (
              workspaces.map((ws) => (
                <button
                  key={ws.id}
                  type="button"
                  onClick={() => handleLoadWorkspace(ws)}
                  className="w-full text-left px-2.5 py-2 text-xs bg-background hover:border-primary/50 border border-borders rounded transition-colors"
                >
                  <div className="font-medium text-textMain truncate">{ws.name}</div>
                  <div className="text-[10px] text-muted font-mono flex justify-between mt-0.5">
                    <span>{ws.selected_backend || ws.selectedBackend || 'aer'}</span>
                    <span>
                      {(ws.circuit_schema || ws.schema)?.gates?.length ?? 0} gates
                    </span>
                  </div>
                </button>
              ))
            )}
          </div>
        </div>
        
        {/* Center Pane: Development (Code + Circuit + Results) */}
        <div className="flex-1 flex flex-col min-w-0 bg-background overflow-y-auto">
          {/* Editor Header */}
          <div className="h-10 border-b border-borders flex items-center px-4 bg-panels shrink-0">
            <div className="flex gap-4">
               <button 
                  className={`text-sm font-medium border-b-2 px-1 py-2 ${activeTab === 'code' ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-textMain'}`}
                  onClick={() => handleTabChange('code')}
                >
                  Code Editor
                </button>
               <button 
                  className={`text-sm font-medium border-b-2 px-1 py-2 ${activeTab === 'builder' ? 'border-primary text-primary' : 'border-transparent text-muted hover:text-textMain'}`}
                  onClick={() => handleTabChange('builder')}
                >
                  Circuit Builder
                </button>
            </div>
          </div>
          
          {/* Main Editing Area */}
          <div className="flex-1 relative min-h-[400px]">
             {activeTab === 'builder' ? (
                <CircuitBuilder circuit={schema} onChange={updateSchemaWithHistory} />
              ) : (
                <CodeEditor 
                  code={code || ""} 
                  onChange={(val) => {
                     setCode(val);
                     setCodeErrorLine(null);
                     setCodeErrorMessage(null);
                  }} 
                  onRun={handleRun}
                  isLoading={isLoading}
                  errorLine={codeErrorLine}
                  errorMessage={codeErrorMessage}
                />
              )}
          </div>
          
          {/* Results Area (Bottom Split) */}
          {exportedQasm && (
            <div className="border-t border-borders bg-panels p-3 space-y-1.5 shrink-0">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold text-primary">Exported OpenQASM 2.0</span>
                <button
                  type="button"
                  onClick={() => setExportedQasm(null)}
                  className="text-muted hover:text-textMain underline"
                >
                  Close
                </button>
              </div>
              <pre className="p-2 rounded bg-background border border-borders text-[11px] font-mono text-textMain max-h-32 overflow-y-auto">
                {exportedQasm}
              </pre>
            </div>
          )}

          <div className="h-1/3 border-t border-borders bg-panels flex flex-col shrink-0 min-h-[300px]">
            <div className="h-10 border-b border-borders flex items-center px-4 shrink-0 bg-background/50 gap-3">
               <span className="text-sm font-medium text-muted uppercase tracking-wider">Results</span>
               {useNoise ? (
                 <span className="text-xs font-normal bg-warning/20 text-warning px-2 py-0.5 rounded">Noise Active (1%)</span>
               ) : (
                 <span className="text-xs font-normal bg-success/15 text-success px-2 py-0.5 rounded">Ideal Simulation</span>
               )}
               {results?.noise_analysis?.hellinger_fidelity !== undefined && (
                 <span className="text-xs font-mono text-muted">
                   Hellinger Fidelity: {results.noise_analysis.hellinger_fidelity.toFixed(4)}
                 </span>
               )}
            </div>
            <div className="flex-1 overflow-y-auto p-4 space-y-4">
              <ResultsPanel 
                  circuitSchema={schema}
                  results={results} 
                  isLoading={isLoading} 
                  error={error} 
                />
              {compareBackend && (compareResults || compareError) && (
                <div className="border-t border-borders pt-4 space-y-2">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold uppercase tracking-wider text-primary">
                      Backend Comparison ({selectedBackend} vs {compareBackend})
                    </span>
                    {compareResults && results && (
                      <span className="font-mono text-muted">
                        TVD: {computeDistributionTvd(results.probabilities, compareResults.probabilities) ?? 'N/A'}
                      </span>
                    )}
                  </div>
                  {compareError ? (
                    <div className="p-3 rounded bg-warning/10 border border-warning/40 text-warning text-xs">
                      {compareBackend}: {compareError}
                    </div>
                  ) : compareResults ? (
                    <Histogram
                      data={compareResults.counts}
                      title={`${compareBackend} Counts (Shots: ${compareResults.backend_info?.shots ?? 1024})`}
                      fillColor="#10B981"
                    />
                  ) : null}
                </div>
              )}
            </div>
          </div>
        </div>
        
        {/* Right Pane: AI Copilot */}
        <div className="w-80 border-l border-borders bg-panels flex flex-col shrink-0">
          <div className="h-10 border-b border-borders flex items-center px-4 shrink-0">
            <span className="text-sm font-medium text-primary flex items-center gap-2">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2l3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01L12 2z"/></svg>
              QORA Copilot
            </span>
          </div>
          
          <div className="flex-1 overflow-y-auto p-4 space-y-4">
             {activeTask && (
                <div className="panel p-3 border-l-4 border-l-success space-y-2">
                  <div className="text-xs font-semibold text-success uppercase">
                    Active Learning Challenge
                  </div>
                  <div className="text-sm font-medium text-textMain">{activeTask.title}</div>
                  <p className="text-xs text-muted">{activeTask.prompt}</p>
                  {activeLearnerId ? (
                    <button
                      onClick={handleSubmitLearningChallenge}
                      disabled={isLoading}
                      className="w-full btn-primary text-xs py-1.5"
                    >
                      Grade & Update Mastery ({activeLearnerId})
                    </button>
                  ) : (
                    <Link href="/learning" className="block text-xs text-primary underline">
                      Select a learner in Adaptive Learning first
                    </Link>
                  )}
                  {learningEval && (
                    <div className="mt-2 pt-2 border-t border-borders text-xs space-y-1">
                      <div className={learningEval.attempt.passed ? 'text-success font-semibold' : 'text-error font-semibold'}>
                        {learningEval.attempt.passed ? 'Passed!' : 'Needs Review'} ({Math.round(learningEval.attempt.score * 100)}%)
                      </div>
                      <p className="text-muted">{learningEval.attempt.evaluation.feedback}</p>
                      {learningEval.detected_misconceptions.map((m, idx) => (
                        <div key={idx} className="p-2 rounded bg-warning/10 border border-warning/30 text-warning">
                          <strong>{m.title}:</strong> {m.corrective_explanation}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
             )}

             {error && (
                <div className="panel p-3 border-l-4 border-l-error">
                  <p className="text-sm font-medium text-error flex items-center gap-2 mb-2">
                    Execution Mismatch
                  </p>
                  <p className="text-xs text-textMain mb-2">Your circuit failed to execute or validate properly.</p>
                  <div className="bg-background rounded p-2 text-xs text-muted font-mono">
                    {error}
                  </div>
                </div>
             )}

             <QuantumTutorPanel
               learnerId={activeLearnerId || undefined}
               circuit={schema}
               code={code}
               taskId={activeTask?.task_id}
               compact
               onApplyVerifiedRepair={handleApplyVerifiedRepair}
             />
          </div>
        </div>
        
      </div>
    </div>
  );
}
