'use client';

import React, { useState } from 'react';
import Link from 'next/link';
import {
  ArrowRight,
  ChevronDown,
  Code2,
  Cpu,
  GraduationCap,
  Layers,
  type LucideIcon,
  Menu,
  ShieldCheck,
  Sliders,
  Sparkles,
  Terminal,
  X,
} from 'lucide-react';

interface ProcessStep {
  number: string;
  title: string;
  description: string;
  accentColor: string;
}

interface SpecCard {
  title: string;
  description: string;
  cornerShape: 'circle-red' | 'square-blue' | 'triangle-dark' | 'square-dark';
  Icon: LucideIcon;
}

interface FaqItem {
  question: string;
  answer: string;
}

const PROCESS_STEPS: ProcessStep[] = [
  {
    number: '01',
    title: 'CONSTRUCT',
    description:
      'Build circuits visually with 16 quantum gates or author Qiskit Python synced with OpenQASM 2.0.',
    accentColor: 'text-[#D02020]',
  },
  {
    number: '02',
    title: 'SIMULATE',
    description:
      'Execute inside an AST-checked sandbox across Qiskit Aer, Cirq, PennyLane, and qBraid backends.',
    accentColor: 'text-[#1040C0]',
  },
  {
    number: '03',
    title: 'VERIFY',
    description:
      'Ground AI explanations, repairs, and BKT mastery in real statevectors and fidelity metrics.',
    accentColor: 'text-[#F0C020]',
  },
];

const PLATFORM_SPECS: SpecCard[] = [
  {
    title: 'Visual & Code IDE',
    description:
      'Drag-and-drop gate palette with undo/redo history, live Monaco Qiskit editor, and OpenQASM export.',
    cornerShape: 'circle-red',
    Icon: Code2,
  },
  {
    title: 'Multi-Backend Engine',
    description:
      'Compare counts, statevectors, noise channels, and TVD across Aer, Cirq, PennyLane, and qBraid.',
    cornerShape: 'square-blue',
    Icon: Cpu,
  },
  {
    title: 'Verified AI Repair',
    description:
      'Diagnose 9 quantum defect categories and generate semantic-checked diffs backed by live execution.',
    cornerShape: 'triangle-dark',
    Icon: Sparkles,
  },
  {
    title: 'Circuit Optimizer',
    description:
      'Eliminate self-inverse pairs, cancel adjacent CNOTs, and merge rotations with fidelity checks.',
    cornerShape: 'square-dark',
    Icon: Sliders,
  },
  {
    title: 'Isolated Sandbox',
    description:
      'AST allowlisting, stripped secrets, OS process caps, and optional no-network Docker containers.',
    cornerShape: 'circle-red',
    Icon: ShieldCheck,
  },
  {
    title: 'Adaptive Learning',
    description:
      'Curated curriculum, progressive hints, 9 visual labs, and Bayesian Knowledge Tracing mastery.',
    cornerShape: 'square-blue',
    Icon: GraduationCap,
  },
];

const FAQS: FaqItem[] = [
  {
    question: 'How does execution-grounded AI work?',
    answer:
      'Every diagnosis, hint, repair proposal, and optimization executes against the Qiskit Aer backend. Candidate edits must pass schema validation, semantic equivalence, and task checks before they can be applied.',
  },
  {
    question: 'Which quantum simulators are supported?',
    answer:
      'QORA runs Qiskit Aer as its primary verified simulator alongside Cirq, PennyLane, and qBraid adapters, supporting depolarizing noise models, Bloch vectors, and Total Variation Distance comparison.',
  },
  {
    question: 'Is registration mandatory to explore?',
    answer:
      'Negative. Guest access lets you open the Quantum Development Lab, Interactive Visual Lab, and 8 Algorithm Demos right away. Creating an account unlocks saved circuit workspaces and BKT mastery tracking.',
  },
  {
    question: 'How is submitted Python code isolated?',
    answer:
      'User Qiskit code passes static AST allowlist verification, environment secret stripping, wall-clock timeouts, OS resource limits, and optional ephemeral Docker container execution with networking disabled.',
  },
];

function CornerMarker({ shape }: { shape: SpecCard['cornerShape'] }) {
  if (shape === 'circle-red') {
    return <div className="absolute top-4 right-4 h-4 w-4 rounded-full bg-[#D02020]" />;
  }
  if (shape === 'square-blue') {
    return <div className="absolute top-4 right-4 h-4 w-4 rounded-none bg-[#1040C0]" />;
  }
  if (shape === 'triangle-dark') {
    return <div className="absolute top-4 right-4 h-4 w-4 clip-triangle bg-[#121212]" />;
  }
  return <div className="absolute top-4 right-4 h-4 w-4 rounded-none bg-[#121212]" />;
}

export default function Home() {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [openFaqIndex, setOpenFaqIndex] = useState<number | null>(0);

  return (
    <div className="bauhaus-landing min-h-screen bg-[#F0F0F0] text-[#121212]">
      {/* Top Navbar */}
      <nav className="sticky top-0 z-40 border-b-4 border-[#121212] bg-white">
        <div className="flex items-center justify-between px-6 py-4">
          <Link href="/" className="flex items-center gap-2 group cursor-pointer">
            <div className="flex items-center" aria-hidden="true">
              <div className="w-6 h-6 rounded-full bg-[#D02020] border-2 border-[#121212] -mr-2 z-10 group-hover:-translate-y-1 transition-transform" />
              <div className="w-6 h-6 rounded-none bg-[#1040C0] border-2 border-[#121212] -mr-2 z-20 group-hover:translate-y-1 transition-transform" />
              <div className="w-6 h-6 clip-triangle bg-[#F0C020] border-2 border-[#121212] z-30 group-hover:-translate-y-1 transition-transform" />
            </div>
            <span className="ml-4 text-3xl font-black uppercase tracking-tighter text-[#121212]">
              QORA
            </span>
          </Link>

          <div className="hidden md:flex items-center gap-6">
            <Link
              href="/development"
              className="font-bold uppercase tracking-widest text-lg hover:text-[#1040C0] transition-colors"
            >
              Dev Lab
            </Link>
            <Link
              href="/learning"
              className="font-bold uppercase tracking-widest text-lg hover:text-[#D02020] transition-colors"
            >
              Learning
            </Link>
            <Link
              href="/auth/login"
              className="font-bold uppercase tracking-widest text-lg hover:text-[#1040C0] transition-colors"
            >
              Sign In
            </Link>
            <Link
              href="/auth/signup"
              className="font-bold uppercase tracking-widest text-lg bg-[#F0C020] px-4 py-1.5 border-2 border-[#121212] shadow-[4px_4px_0px_0px_#121212] hover:bg-[#D02020] hover:text-white transition-mechanical"
            >
              Sign Up
            </Link>
          </div>

          <button
            type="button"
            aria-label={mobileMenuOpen ? 'Close navigation menu' : 'Open navigation menu'}
            onClick={() => setMobileMenuOpen((prev) => !prev)}
            className="md:hidden p-1 text-[#121212]"
          >
            {mobileMenuOpen ? <X className="w-8 h-8" /> : <Menu className="w-8 h-8" />}
          </button>
        </div>

        {mobileMenuOpen && (
          <div className="md:hidden border-t-4 border-[#121212] bg-[#F0F0F0] px-6 py-4 flex flex-col gap-4">
            <Link
              href="/development"
              onClick={() => setMobileMenuOpen(false)}
              className="font-bold uppercase tracking-widest text-lg hover:text-[#1040C0]"
            >
              Dev Lab
            </Link>
            <Link
              href="/learning"
              onClick={() => setMobileMenuOpen(false)}
              className="font-bold uppercase tracking-widest text-lg hover:text-[#D02020]"
            >
              Learning
            </Link>
            <Link
              href="/auth/login"
              onClick={() => setMobileMenuOpen(false)}
              className="font-bold uppercase tracking-widest text-lg hover:text-[#1040C0]"
            >
              Sign In
            </Link>
            <Link
              href="/auth/signup"
              onClick={() => setMobileMenuOpen(false)}
              className="font-bold uppercase tracking-widest text-lg bg-[#F0C020] px-4 py-2 border-2 border-[#121212] text-center shadow-[4px_4px_0px_0px_#121212]"
            >
              Sign Up
            </Link>
          </div>
        )}
      </nav>

      <main>
        {/* Split Bauhaus Hero Section */}
        <section className="relative flex flex-col lg:flex-row border-b-4 border-[#121212] min-h-[85vh]">
          <div className="flex-1 flex flex-col justify-center p-8 md:p-16 lg:p-24 bg-[#F0F0F0] lg:border-r-4 border-[#121212] z-10">
            <h1 className="text-5xl sm:text-7xl lg:text-[5.25rem] xl:text-[6rem] font-black uppercase leading-[0.85] tracking-tighter mb-8 text-[#121212]">
              The <span className="text-[#D02020]">Construct</span>
              <br />
              <span className="whitespace-nowrap">
                Of <span className="text-[#1040C0]">Quantum</span>
              </span>
            </h1>

            <p className="text-xl md:text-2xl font-medium max-w-xl mb-12 border-l-4 border-[#F0C020] pl-6 py-2 text-[#121212]">
              An execution-grounded approach to quantum circuit engineering and adaptive learning.
              Visual circuits. Verified AI repair. Build systems, inspect states.
            </p>

            <div className="flex flex-col sm:flex-row gap-6">
              <Link
                href="/development"
                className="relative inline-flex items-center justify-center font-bold uppercase tracking-wider border-4 border-[#121212] transition-mechanical active:translate-x-[4px] active:translate-y-[4px] active:shadow-none px-8 py-4 text-lg md:text-xl bg-[#D02020] text-white shadow-[6px_6px_0px_0px_#121212] hover:bg-[#D02020]/90 rounded-none"
              >
                Open Dev Lab
                <ArrowRight className="ml-2 w-6 h-6" strokeWidth={2.5} />
              </Link>
              <Link
                href="/learning"
                className="relative inline-flex items-center justify-center font-bold uppercase tracking-wider border-4 border-[#121212] transition-mechanical active:translate-x-[4px] active:translate-y-[4px] active:shadow-none px-8 py-4 text-lg md:text-xl bg-[#F0C020] text-[#121212] shadow-[6px_6px_0px_0px_#121212] hover:bg-[#F0C020]/90 rounded-none"
              >
                Learning Hub
              </Link>
            </div>
          </div>

          <div className="flex-1 bg-[#1040C0] relative overflow-hidden min-h-[400px] flex items-center justify-center pattern-dots-white border-t-4 lg:border-t-0 border-[#121212]">
            <div className="relative w-[300px] h-[300px] md:w-[500px] md:h-[500px]" aria-hidden="true">
              {/* Rotating Bauhaus Yellow Circle */}
              <div className="absolute top-10 right-10 w-[250px] h-[250px] md:w-[400px] md:h-[400px] rounded-full bg-[#F0C020] border-4 border-[#121212] shadow-[16px_16px_0px_0px_#121212] animate-[spin_60s_linear_infinite]" />
              {/* Rotated Bauhaus Red Square with Black Core */}
              <div className="absolute bottom-10 left-10 w-[200px] h-[200px] md:w-[300px] md:h-[300px] rounded-none bg-[#D02020] border-4 border-[#121212] shadow-[16px_16px_0px_0px_#121212] rotate-45 flex items-center justify-center">
                <div className="w-[100px] h-[100px] rounded-full bg-[#121212]" />
              </div>
              {/* Center Bauhaus White Triangle with Q */}
              <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-[150px] h-[150px] md:w-[200px] md:h-[200px] clip-triangle bg-white border-4 border-[#121212] z-10 flex items-end justify-center pb-8 shadow-[8px_8px_0px_0px_#121212]">
                <span className="font-black text-6xl tracking-tighter text-[#121212]">Q</span>
              </div>
            </div>
          </div>
        </section>

        {/* The Process Section */}
        <section id="process" className="bg-[#121212] text-white py-24 px-6 md:px-12 lg:px-24 border-b-4 border-black">
          <div className="max-w-7xl mx-auto">
            <h2 className="text-5xl md:text-7xl font-black uppercase tracking-tighter mb-16 text-center text-white">
              The <span className="text-[#F0C020]">Process</span>
            </h2>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-12 relative">
              <div className="hidden md:block absolute top-12 left-[10%] right-[10%] h-1 bg-[#444] z-0" />
              {PROCESS_STEPS.map((step) => (
                <div key={step.number} className="relative z-10 flex flex-col items-center text-center">
                  <div className="w-24 h-24 mb-8 bg-white text-[#121212] flex items-center justify-center font-black text-4xl border-4 border-[#121212] shadow-[8px_8px_0px_0px_#F0C020] rotate-12 hover:rotate-0 transition-mechanical">
                    <span className={`-rotate-12 hover:rotate-0 transition-mechanical block ${step.accentColor}`}>
                      {step.number}
                    </span>
                  </div>
                  <h3 className="text-3xl font-bold uppercase tracking-tight mb-4 text-white">
                    {step.title}
                  </h3>
                  <p className="text-lg text-gray-300 font-medium max-w-xs">{step.description}</p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* Platform Specs Grid */}
        <section
          id="specs"
          className="bg-[#F0F0F0] py-24 px-6 md:px-12 lg:px-24 border-b-4 border-[#121212] pattern-dots"
        >
          <div className="max-w-7xl mx-auto">
            <div className="flex flex-col md:flex-row justify-between items-end mb-16 gap-8">
              <h2 className="text-5xl md:text-7xl font-black uppercase tracking-tighter bg-white inline-block p-4 border-4 border-[#121212] shadow-[8px_8px_0px_0px_#121212] text-[#121212]">
                Platform
                <br />
                Specs
              </h2>
              <p className="text-xl font-bold uppercase tracking-widest max-w-sm text-right bg-[#1040C0] text-white p-4 border-4 border-[#121212]">
                Engineered for verified quantum performance.
              </p>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-8">
              {PLATFORM_SPECS.map((spec) => {
                const IconComponent = spec.Icon;
                return (
                  <div
                    key={spec.title}
                    className="relative bg-white border-4 border-[#121212] shadow-[8px_8px_0px_0px_#121212] p-6 md:p-8 transition-mechanical hover:-translate-y-2 group"
                  >
                    <CornerMarker shape={spec.cornerShape} />
                    <div className="w-16 h-16 border-4 border-[#121212] flex items-center justify-center mb-6 bg-[#F0F0F0] group-hover:bg-[#F0C020] transition-colors">
                      <IconComponent className="w-8 h-8 text-[#121212]" strokeWidth={2.2} />
                    </div>
                    <h3 className="text-2xl font-black uppercase tracking-tight mb-2 text-[#121212]">
                      {spec.title}
                    </h3>
                    <p className="font-medium text-gray-700">{spec.description}</p>
                  </div>
                );
              })}
            </div>
          </div>
        </section>

        {/* Metrics Band */}
        <section className="bg-[#F0C020] border-b-4 border-[#121212] flex flex-col md:flex-row">
          <div className="flex-1 p-12 md:p-24 border-b-4 md:border-b-0 md:border-r-4 border-[#121212] flex flex-col items-center justify-center text-center">
            <div className="text-7xl md:text-8xl font-black tracking-tighter mb-4 text-[#D02020]">
              4
            </div>
            <div className="text-2xl font-bold uppercase tracking-widest border-t-4 border-[#121212] pt-4 w-full text-[#121212]">
              Quantum Backends
            </div>
          </div>

          <div className="flex-1 p-12 md:p-24 border-b-4 md:border-b-0 md:border-r-4 border-[#121212] flex flex-col items-center justify-center text-center bg-white">
            <div className="text-7xl md:text-8xl font-black tracking-tighter mb-4 text-[#1040C0]">
              17
            </div>
            <div className="text-2xl font-bold uppercase tracking-widest border-t-4 border-[#121212] pt-4 w-full text-[#121212]">
              Visual Labs &amp; Demos
            </div>
          </div>

          <div className="flex-1 p-12 md:p-24 flex flex-col items-center justify-center text-center">
            <div className="text-7xl md:text-8xl font-black tracking-tighter mb-4 text-[#121212]">
              600
            </div>
            <div className="text-2xl font-bold uppercase tracking-widest border-t-4 border-[#121212] pt-4 w-full text-[#121212]">
              Benchmark Records
            </div>
          </div>
        </section>

        {/* Core Workspaces Section */}
        <section id="workspaces" className="py-24 px-6 md:px-12 lg:px-24 border-b-4 border-[#121212] bg-white">
          <div className="max-w-7xl mx-auto">
            <h2 className="text-5xl md:text-7xl font-black uppercase tracking-tighter mb-16 text-center text-[#121212]">
              Core <span className="text-[#1040C0]">Workspaces</span>
            </h2>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-12">
              <div className="relative border-4 border-[#121212] p-8 md:p-12 shadow-[8px_8px_0px_0px_#121212] bg-[#F0F0F0] flex flex-col justify-between">
                <div className="absolute -top-6 -left-6 w-12 h-12 bg-[#D02020] border-4 border-[#121212] flex items-center justify-center text-white">
                  <Terminal className="w-6 h-6" strokeWidth={2.5} />
                </div>
                <p className="text-2xl font-bold leading-tight mb-8 uppercase tracking-tight text-[#121212]">
                  &ldquo;Design circuits on an interactive 16-gate canvas, write Qiskit code, and apply simulator-verified AI repairs and optimizations.&rdquo;
                </p>
                <div className="flex flex-wrap items-center justify-between gap-4 border-t-4 border-[#121212] pt-6">
                  <div className="flex items-center gap-4">
                    <div className="w-16 h-16 rounded-none border-4 border-[#121212] bg-[#1040C0] text-white flex items-center justify-center font-black text-2xl">
                      <Layers className="w-7 h-7" strokeWidth={2.5} />
                    </div>
                    <div>
                      <div className="font-black text-xl uppercase tracking-wider text-[#121212]">
                        Development Lab
                      </div>
                      <div className="font-bold text-[#D02020] uppercase">
                        IDE · Sandbox · AI Copilot
                      </div>
                    </div>
                  </div>
                  <Link
                    href="/development"
                    className="inline-flex items-center font-bold uppercase tracking-wider border-4 border-[#121212] bg-white px-4 py-2 text-sm shadow-[4px_4px_0px_0px_#121212] hover:bg-[#F0C020] transition-mechanical"
                  >
                    Launch <ArrowRight className="ml-1.5 w-4 h-4" />
                  </Link>
                </div>
              </div>

              <div className="relative border-4 border-[#121212] p-8 md:p-12 shadow-[8px_8px_0px_0px_#121212] bg-[#F0F0F0] flex flex-col justify-between">
                <div className="absolute -top-6 -left-6 w-12 h-12 bg-[#D02020] border-4 border-[#121212] flex items-center justify-center text-white">
                  <GraduationCap className="w-6 h-6" strokeWidth={2.5} />
                </div>
                <p className="text-2xl font-bold leading-tight mb-8 uppercase tracking-tight text-[#121212]">
                  &ldquo;Master superposition, entanglement, and quantum algorithms through structured lessons, 9 visual labs, and Bayesian mastery tracking.&rdquo;
                </p>
                <div className="flex flex-wrap items-center justify-between gap-4 border-t-4 border-[#121212] pt-6">
                  <div className="flex items-center gap-4">
                    <div className="w-16 h-16 rounded-full border-4 border-[#121212] bg-[#F0C020] text-[#121212] flex items-center justify-center font-black text-2xl">
                      <Cpu className="w-7 h-7" strokeWidth={2.5} />
                    </div>
                    <div>
                      <div className="font-black text-xl uppercase tracking-wider text-[#121212]">
                        Learning Hub
                      </div>
                      <div className="font-bold text-[#D02020] uppercase">
                        Curriculum · Tutor · BKT
                      </div>
                    </div>
                  </div>
                  <Link
                    href="/learning"
                    className="inline-flex items-center font-bold uppercase tracking-wider border-4 border-[#121212] bg-white px-4 py-2 text-sm shadow-[4px_4px_0px_0px_#121212] hover:bg-[#F0C020] transition-mechanical"
                  >
                    Explore <ArrowRight className="ml-1.5 w-4 h-4" />
                  </Link>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Interactive Bauhaus FAQ Section */}
        <section id="inquiries" className="py-24 px-6 md:px-12 lg:px-24 border-b-4 border-[#121212] bg-[#D02020]">
          <div className="max-w-4xl mx-auto">
            <h2 className="text-5xl md:text-7xl font-black uppercase tracking-tighter mb-16 text-white text-center">
              Inquiries
            </h2>

            <div className="space-y-6">
              {FAQS.map((faq, idx) => {
                const isOpen = openFaqIndex === idx;
                return (
                  <div
                    key={faq.question}
                    className={`border-4 border-[#121212] transition-mechanical overflow-hidden ${
                      isOpen
                        ? 'bg-white shadow-[8px_8px_0px_0px_#121212]'
                        : 'bg-[#F0F0F0] hover:bg-white'
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => setOpenFaqIndex(isOpen ? null : idx)}
                      aria-expanded={isOpen}
                      className="w-full p-6 md:p-8 flex items-center justify-between gap-4 font-black text-xl md:text-3xl uppercase tracking-tight text-left text-[#121212]"
                    >
                      <span>{faq.question}</span>
                      <ChevronDown
                        className={`w-8 h-8 flex-shrink-0 transition-transform duration-300 ${
                          isOpen ? 'rotate-180' : ''
                        }`}
                        strokeWidth={2.5}
                      />
                    </button>
                    <div
                      className={`overflow-hidden transition-all duration-300 bg-[#FFF9C4] ${
                        isOpen ? 'max-h-64 border-t-4 border-[#121212]' : 'max-h-0'
                      }`}
                    >
                      <p className="p-6 md:p-8 text-lg font-medium text-[#121212]">{faq.answer}</p>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        </section>
      </main>

      {/* Bauhaus Footer */}
      <footer className="bg-[#121212] text-white pt-24 pb-12 px-6 md:px-12 lg:px-24">
        <div className="max-w-7xl mx-auto grid grid-cols-1 md:grid-cols-4 gap-12 mb-16">
          <div className="col-span-1 md:col-span-2">
            <div className="flex items-center gap-2 mb-8">
              <div className="w-8 h-8 rounded-full bg-[#D02020] border-2 border-white" />
              <span className="text-4xl font-black uppercase tracking-tighter text-white">QORA</span>
            </div>
            <p className="text-gray-400 font-medium max-w-sm mb-8">
              Constructing verifiable quantum development and adaptive learning through deterministic
              simulation and execution-grounded AI.
            </p>
          </div>

          <div>
            <h4 className="font-bold uppercase tracking-widest mb-6 border-b-2 border-[#444] pb-2 inline-block text-white">
              Workspaces
            </h4>
            <ul className="space-y-4 text-gray-400 font-medium">
              <li>
                <Link href="/development" className="hover:text-white transition-colors">
                  Development Lab
                </Link>
              </li>
              <li>
                <Link href="/learning" className="hover:text-white transition-colors">
                  Learning Hub
                </Link>
              </li>
              <li>
                <Link href="/auth/login" className="hover:text-white transition-colors">
                  Sign In
                </Link>
              </li>
              <li>
                <Link href="/auth/signup" className="hover:text-white transition-colors">
                  Create Account
                </Link>
              </li>
            </ul>
          </div>

          <div>
            <h4 className="font-bold uppercase tracking-widest mb-6 border-b-2 border-[#444] pb-2 inline-block text-white">
              System
            </h4>
            <ul className="space-y-4 text-gray-400 font-medium">
              <li>
                <a href="#process" className="hover:text-white transition-colors">
                  The Process
                </a>
              </li>
              <li>
                <a href="#specs" className="hover:text-white transition-colors">
                  Platform Specs
                </a>
              </li>
              <li>
                <a href="#workspaces" className="hover:text-white transition-colors">
                  Core Workspaces
                </a>
              </li>
              <li>
                <a href="#inquiries" className="hover:text-white transition-colors">
                  Inquiries
                </a>
              </li>
            </ul>
          </div>
        </div>

        <div className="max-w-7xl mx-auto border-t-4 border-[#444] pt-8 flex flex-col md:flex-row justify-between items-center gap-4 text-gray-400 font-medium">
          <p>© 2026 QORA QUANTUM PLATFORM.</p>
          <div className="flex gap-6 text-sm uppercase tracking-wider">
            <Link href="/development" className="hover:text-white transition-colors">
              IDE
            </Link>
            <Link href="/learning" className="hover:text-white transition-colors">
              Curriculum
            </Link>
            <a
              href="https://github.com/diiyeah/Qora"
              target="_blank"
              rel="noreferrer"
              className="hover:text-white transition-colors"
            >
              GitHub
            </a>
          </div>
        </div>
      </footer>
    </div>
  );
}
