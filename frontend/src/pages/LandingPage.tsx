import { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Cpu,
  FileCode2,
  FileText,
  GitCompare,
  Lock,
  ShieldCheck,
  Terminal,
  UploadCloud,
  XCircle,
} from 'lucide-react';
import { Badge } from '../components/common/Badge';
import { Button } from '../components/common/Button';

type SampleStage = 'failure' | 'diagnosis' | 'repair' | 'verification';

const SAMPLE_STAGES: Array<{
  id: SampleStage;
  step: string;
  label: string;
}> = [
  { id: 'failure', step: '01', label: 'Original Execution Failure' },
  { id: 'diagnosis', step: '02', label: 'Problematic Cell Identified' },
  { id: 'repair', step: '03', label: 'Proposed Path Repair' },
  { id: 'verification', step: '04', label: 'Execution vs. Scientific Result' },
];

const WORKFLOW_SEQUENCE = [
  { num: '01', title: 'Upload', text: 'Upload a Python .ipynb notebook alongside optional CSV/JSON datasets or requirements.txt.' },
  { num: '02', title: 'Analyze', text: 'Run deterministic AST/dependency checks and, if authorized, baseline execution and Agnes AI.' },
  { num: '03', title: 'Inspect', text: 'Examine confirmed runtime failures alongside potential risks with cell-level evidence.' },
  { num: '04', title: 'Review', text: 'Compare side-by-side code diffs or cell moves. Accept, reject, or edit each proposal.' },
  { num: '05', title: 'Apply', text: 'Generate a new immutable notebook version with cleared outputs—preserving original bytes.' },
  { num: '06', title: 'Execute', text: 'Run the selected version inside a fresh, network-disabled Python container.' },
  { num: '07', title: 'Verify & Report', text: 'Evaluate verification checks separately from scientific validity and export .ipynb, HTML, or ZIP.' },
];

export function LandingPage() {
  const [stage, setStage] = useState<SampleStage>('failure');

  return (
    <div id="home">
      {/* Hero Section */}
      <section className="ng-lab-grid border-b border-[#DED8C8]">
        <div className="mx-auto max-w-7xl px-4 py-16 sm:px-6 sm:py-22 lg:px-8">
          <div className="grid items-start gap-12 lg:grid-cols-12">
            <div className="lg:col-span-6 space-y-6 ng-reveal">
              <div className="inline-flex items-center gap-2 rounded-md border border-[#D4CDBA] bg-white px-3 py-1 font-mono text-[11px] font-medium text-[#333B48]">
                <span className="h-2 w-2 rounded-full bg-[#B83B1D]" />
                SCIENTIFIC NOTEBOOK AUDITING &amp; VERIFICATION
              </div>

              <h1 className="font-editorial text-4xl font-medium tracking-tight text-[#14181F] sm:text-5xl lg:text-[3.4rem] lg:leading-[1.08]">
                A notebook that ran yesterday isn&apos;t{' '}
                <span className="italic text-[#163E72]">reproducible</span> today.
              </h1>

              <p className="max-w-xl text-base leading-relaxed text-[#47505E]">
                NotebookGuard audits Jupyter notebooks for hidden kernel state, broken cell order,
                missing packages, and local file paths. Review evidence-backed repair proposals,
                preserve your original file, and verify execution in an isolated container.
              </p>

              <div className="flex flex-wrap items-center gap-3.5 pt-1">
                <Link to="/upload">
                  <Button
                    variant="signal"
                    size="lg"
                    icon={<UploadCloud className="h-4 w-4" />}
                  >
                    Upload a Notebook
                  </Button>
                </Link>
                <a href="#sample-audit">
                  <Button
                    variant="secondary"
                    size="lg"
                    icon={<ArrowRight className="h-4 w-4" />}
                  >
                    Inspect Sample Audit
                  </Button>
                </a>
              </div>

              <div className="grid grid-cols-3 gap-4 border-t border-[#DED8C8] pt-5 max-w-lg text-xs">
                <div>
                  <div className="font-mono text-[10px] uppercase tracking-wider text-[#5D6675]">
                    Original File
                  </div>
                  <div className="mt-1 font-semibold text-[#14181F]">Immutable SHA-256</div>
                </div>
                <div>
                  <div className="font-mono text-[10px] uppercase tracking-wider text-[#5D6675]">
                    Modifications
                  </div>
                  <div className="mt-1 font-semibold text-[#14181F]">Human-Approved Diffs</div>
                </div>
                <div>
                  <div className="font-mono text-[10px] uppercase tracking-wider text-[#5D6675]">
                    Verification
                  </div>
                  <div className="mt-1 font-semibold text-[#14181F]">Clean Sandbox Run</div>
                </div>
              </div>
            </div>

            {/* Interactive Sample Audit Visualization */}
            <div id="sample-audit" className="lg:col-span-6 ng-reveal ng-reveal-delay-1">
              <div className="rounded-xl border border-[#C8C0AC] bg-white shadow-[0_12px_36px_-18px_rgba(20,24,31,0.22)] overflow-hidden">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#ECE8DC] bg-[#FCFBF8] px-4 py-3">
                  <div className="flex items-center gap-2 font-mono text-xs text-[#14181F]">
                    <FileCode2 className="h-4 w-4 text-[#163E72]" aria-hidden="true" />
                    <span>experiment_sample.ipynb</span>
                  </div>
                  <Badge tone="amber">SAMPLE AUDIT DATA</Badge>
                </div>

                {/* Stage Switcher */}
                <div className="grid grid-cols-2 sm:grid-cols-4 border-b border-[#ECE8DC] bg-[#F6F4EE]">
                  {SAMPLE_STAGES.map((item) => {
                    const active = stage === item.id;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => setStage(item.id)}
                        className={`px-3 py-2.5 text-left transition-colors cursor-pointer border-b-2 ${
                          active
                            ? 'border-[#163E72] bg-white text-[#14181F]'
                            : 'border-transparent text-[#5D6675] hover:text-[#14181F]'
                        }`}
                      >
                        <div className="font-mono text-[10px] text-[#163E72]">{item.step}</div>
                        <div className="text-[11px] font-medium leading-tight mt-0.5">
                          {item.label}
                        </div>
                      </button>
                    );
                  })}
                </div>

                {/* Specimen Body */}
                <div className="p-5 space-y-4">
                  <div className="ng-code-well rounded-lg p-4 font-mono text-xs leading-relaxed">
                    <div className="mb-2 flex items-center justify-between text-[11px] text-slate-400">
                      <span>Cell #2 · Python</span>
                      <span>
                        {stage === 'repair' || stage === 'verification'
                          ? 'Repaired Copy (v2)'
                          : 'Original (v1)'}
                      </span>
                    </div>
                    <pre className="overflow-x-auto">
                      <code>
                        {stage === 'repair' || stage === 'verification'
                          ? `import pandas as pd\n\ndf = pd.read_csv("data/data.csv")\ndf.head()`
                          : `import pandas as pd\n\ndf = pd.read_csv("C:/Users/.../data.csv")\ndf.head()`}
                      </code>
                    </pre>
                  </div>

                  {stage === 'failure' ? (
                    <div className="rounded-lg border border-[#FECACA] bg-[#FEF2F2] p-3.5 text-xs text-[#7F1D1D] space-y-1">
                      <div className="flex items-center gap-2 font-semibold">
                        <XCircle className="h-4 w-4 text-[#B91C1C]" />
                        Sandbox Baseline Failed at Cell #2
                      </div>
                      <div className="font-mono text-[11px]">
                        FileNotFoundError: [Errno 2] No such file or directory: &apos;C:/Users/.../data.csv&apos;
                      </div>
                    </div>
                  ) : null}

                  {stage === 'diagnosis' ? (
                    <div className="rounded-lg border border-[#F3D89B] bg-[#FEF7E6] p-3.5 text-xs text-[#7C4706] space-y-1.5">
                      <div className="flex items-center justify-between">
                        <span className="flex items-center gap-1.5 font-semibold">
                          <AlertTriangle className="h-4 w-4 text-[#B45309]" />
                          Hardcoded Local Path (High Severity)
                        </span>
                        <Badge tone="crimson">Confirmed Runtime Failure</Badge>
                      </div>
                      <p>
                        AST inspection flagged an absolute Windows path literal. An uploaded resource
                        matching <code className="font-mono">data.csv</code> is staged at{' '}
                        <code className="font-mono">data/data.csv</code>.
                      </p>
                    </div>
                  ) : null}

                  {stage === 'repair' ? (
                    <div className="rounded-lg border border-[#C5D6F6] bg-[#EFF4FF] p-3.5 text-xs text-[#163E72] space-y-1.5">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold">
                          Proposed Replacement (Pending Human Approval)
                        </span>
                        <Badge tone="indigo">replace_cell</Badge>
                      </div>
                      <p>
                        Replaces <code className="font-mono">&quot;C:/Users/.../data.csv&quot;</code>{' '}
                        with <code className="font-mono">&quot;data/data.csv&quot;</code>. Applying
                        creates <code className="font-mono">v2</code> while keeping original bytes intact.
                      </p>
                    </div>
                  ) : null}

                  {stage === 'verification' ? (
                    <div className="grid gap-3 sm:grid-cols-2 text-xs">
                      <div className="rounded-lg border border-[#B6E7CB] bg-[#ECFDF3] p-3 text-[#146C3B]">
                        <div className="flex items-center gap-1.5 font-semibold">
                          <CheckCircle2 className="h-4 w-4" />
                          Execution Reproducibility: Passed
                        </div>
                        <p className="mt-1 text-[11px]">
                          All code cells completed cleanly in an isolated container.
                        </p>
                      </div>
                      <div className="rounded-lg border border-[#D5CEBC] bg-[#F6F4EE] p-3 text-[#333B48]">
                        <div className="font-semibold">Scientific Result: Not Tested</div>
                        <p className="mt-1 text-[11px] text-[#5D6675]">
                          Clean execution does not automatically verify numerical or scientific validity.
                        </p>
                      </div>
                    </div>
                  ) : null}
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Capabilities — Asymmetric Editorial Layout */}
      <section id="features" className="mx-auto max-w-7xl px-4 py-18 sm:px-6 lg:px-8">
        <div className="max-w-2xl space-y-2">
          <div className="font-mono text-xs font-medium uppercase tracking-widest text-[#163E72]">
            Capabilities
          </div>
          <h2 className="font-editorial text-3xl font-medium text-[#14181F] sm:text-4xl">
            Built around evidence, human judgment, and clean execution
          </h2>
        </div>

        <div className="mt-10 grid gap-5 lg:grid-cols-12">
          <div className="ng-surface rounded-xl p-6 lg:col-span-7 flex flex-col justify-between space-y-5">
            <div className="space-y-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-lg border border-[#DED8C8] bg-[#F6F4EE] text-[#163E72]">
                <Terminal className="h-5 w-5" aria-hidden="true" />
              </div>
              <h3 className="font-editorial text-2xl font-medium text-[#14181F]">
                Notebook Analysis
              </h3>
              <p className="text-sm leading-relaxed text-[#47505E]">
                Combines deterministic Python AST def-use ordering, Ruff checks, import vs. sandbox
                package inventory, and literal path inspection with optional runtime baseline
                execution—clearly separating confirmed failures from potential static suspicions.
              </p>
            </div>
            <div className="flex flex-wrap gap-2 pt-2 border-t border-[#ECE8DC]">
              <Badge tone="sky">Static AST &amp; Ruff</Badge>
              <Badge tone="crimson">Runtime Tracebacks</Badge>
              <Badge tone="amber">Randomness &amp; Paths</Badge>
            </div>
          </div>

          <div className="ng-surface rounded-xl p-6 lg:col-span-5 flex flex-col justify-between space-y-5 bg-[#FCFBF8]">
            <div className="space-y-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-lg border border-[#DED8C8] bg-[#F6F4EE] text-[#B83B1D]">
                <GitCompare className="h-5 w-5" aria-hidden="true" />
              </div>
              <h3 className="font-editorial text-2xl font-medium text-[#14181F]">
                AI-Assisted Repairs
              </h3>
              <p className="text-sm leading-relaxed text-[#47505E]">
                With explicit opt-in consent, Agnes AI inspects minimized code and tracebacks to
                draft reviewable cell replacements and reorderings. Nothing is ever applied
                without your approval.
              </p>
            </div>
            <div className="font-mono text-[11px] text-[#5D6675] pt-2 border-t border-[#ECE8DC]">
              Accept · Reject · Edit with SHA-256 source integrity
            </div>
          </div>

          <div className="ng-surface rounded-xl p-6 lg:col-span-4 space-y-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-[#DED8C8] bg-[#F6F4EE] text-[#14181F]">
              <Cpu className="h-4 w-4" aria-hidden="true" />
            </div>
            <h3 className="text-base font-semibold text-[#14181F]">Isolated Execution</h3>
            <p className="text-sm leading-relaxed text-[#47505E]">
              Selected versions run top-to-bottom in a fresh Python kernel inside a restricted,
              network-disabled container with staged read-only inputs.
            </p>
          </div>

          <div className="ng-surface rounded-xl p-6 lg:col-span-4 space-y-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-[#DED8C8] bg-[#F6F4EE] text-[#146C3B]">
              <ShieldCheck className="h-4 w-4" aria-hidden="true" />
            </div>
            <h3 className="text-base font-semibold text-[#14181F]">Reproducibility Verification</h3>
            <p className="text-sm leading-relaxed text-[#47505E]">
              Evaluates execution reproducibility and scientific result reproducibility separately
              against concrete check evidence—never conflating the two.
            </p>
          </div>

          <div className="ng-surface rounded-xl p-6 lg:col-span-4 space-y-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-[#DED8C8] bg-[#F6F4EE] text-[#163E72]">
              <FileText className="h-4 w-4" aria-hidden="true" />
            </div>
            <h3 className="text-base font-semibold text-[#14181F]">Evidence-Based Reporting</h3>
            <p className="text-sm leading-relaxed text-[#47505E]">
              Documents baseline vs. repaired runs, environment manifests, limitations, and exports
              the corrected <code className="font-mono">.ipynb</code>, HTML report, or ZIP package.
            </p>
          </div>
        </div>
      </section>

      {/* Workflow Sequence */}
      <section id="workflow" className="border-y border-[#DED8C8] bg-[#EFECE3]/70">
        <div className="mx-auto max-w-7xl px-4 py-18 sm:px-6 lg:px-8">
          <div className="max-w-2xl space-y-2">
            <div className="font-mono text-xs font-medium uppercase tracking-widest text-[#163E72]">
              How It Works
            </div>
            <h2 className="font-editorial text-3xl font-medium text-[#14181F]">
              Seven deliberate steps from raw upload to verified report
            </h2>
          </div>

          <ol className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-7">
            {WORKFLOW_SEQUENCE.map((item) => (
              <li
                key={item.num}
                className="rounded-xl border border-[#D5CEBC] bg-white p-4 flex flex-col justify-between"
              >
                <div>
                  <span className="font-mono text-xs font-semibold text-[#B83B1D]">
                    {item.num}
                  </span>
                  <h3 className="mt-1.5 text-sm font-semibold text-[#14181F]">{item.title}</h3>
                  <p className="mt-1.5 text-xs leading-relaxed text-[#5D6675]">{item.text}</p>
                </div>
              </li>
            ))}
          </ol>
        </div>
      </section>

      {/* Scientific Reproducibility vs Execution Reproducibility */}
      <section id="about" className="mx-auto max-w-7xl px-4 py-18 sm:px-6 lg:px-8">
        <div className="rounded-2xl border border-[#C8C0AC] bg-white p-6 sm:p-10">
          <div className="grid gap-8 lg:grid-cols-12 lg:items-center">
            <div className="lg:col-span-5 space-y-3">
              <div className="font-mono text-xs font-medium uppercase tracking-widest text-[#B83B1D]">
                Core Principle
              </div>
              <h2 className="font-editorial text-3xl font-medium text-[#14181F]">
                Successful execution does not prove scientific reproducibility.
              </h2>
              <p className="text-sm leading-relaxed text-[#47505E]">
                A clean run confirms that every cell executes without raising an error in the
                recorded container environment. NotebookGuard explicitly separates execution status
                from scientific numerical verification so researchers never confuse runnable code
                with reproduced experimental claims.
              </p>
            </div>

            <div className="lg:col-span-7 grid gap-4 sm:grid-cols-2">
              <div className="rounded-xl border border-[#B6E7CB] bg-[#ECFDF3]/70 p-5 space-y-2">
                <div className="flex items-center gap-2 text-sm font-semibold text-[#146C3B]">
                  <CheckCircle2 className="h-4 w-4" />
                  Execution Reproducibility
                </div>
                <p className="text-xs leading-relaxed text-[#1E4630]">
                  Verifies that all code cells execute sequentially in a fresh Python kernel with
                  pinned dependencies, staged datasets, and zero runtime errors.
                </p>
              </div>

              <div className="rounded-xl border border-[#D5CEBC] bg-[#F6F4EE] p-5 space-y-2">
                <div className="flex items-center gap-2 text-sm font-semibold text-[#14181F]">
                  <Lock className="h-4 w-4 text-[#5D6675]" />
                  Scientific Result Reproducibility
                </div>
                <p className="text-xs leading-relaxed text-[#47505E]">
                  Reported as <code className="font-mono font-medium">not_tested</code> unless
                  explicit numerical comparison evidence and tolerances are evaluated against a
                  valid reference.
                </p>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Final CTA */}
      <section className="border-t border-[#DED8C8] bg-[#FCFBF8]">
        <div className="mx-auto flex max-w-7xl flex-col items-start justify-between gap-6 px-4 py-14 sm:flex-row sm:items-center sm:px-6 lg:px-8">
          <div className="space-y-1.5">
            <h2 className="font-editorial text-2xl font-medium text-[#14181F] sm:text-3xl">
              Ready to audit a Jupyter notebook?
            </h2>
            <p className="text-sm text-[#5D6675]">
              Inspect cells, review proposed repairs, and verify execution in an isolated environment.
            </p>
          </div>
          <Link to="/upload">
            <Button variant="signal" size="lg" icon={<ArrowRight className="h-4 w-4" />}>
              Start Notebook Audit
            </Button>
          </Link>
        </div>
      </section>
    </div>
  );
}
