/**
 * Mock fixtures matching BACKEND.md DTOs for parallel frontend development (Owner: Member 1).
 * Mock mode must be clearly labeled in UI and disabled for integrated demos.
 */

import type {
  Analysis,
  Cell,
  Environment,
  Execution,
  Issue,
  Job,
  Notebook,
  NotebookHistory,
  Repair,
  Report,
  Verification,
  Version,
} from '../types/api';

export const mockSandboxEnvironment: Environment = {
  image_id: 'sha256:9f4c82b1d7e0a3c1b2e4d5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0c1d2e3f4a5b6',
  python_version: '3.11.9',
  platform: 'Linux-x86_64-glibc2.36',
  packages: {
    numpy: '1.26.4',
    pandas: '2.2.2',
    scipy: '1.13.1',
    'scikit-learn': '1.5.1',
    matplotlib: '3.9.0',
    seaborn: '0.13.2',
    joblib: '1.4.2',
    nbclient: '0.10.0',
    ipykernel: '6.29.5',
  },
  network_enabled: false,
  resource_hashes: {
    'data/sales_2025.csv': '4a7d1ed414474e4033ac29ccb8653d9b',
    'requirements.txt': '8f14e45fceea167a5a36dedd4bea2543',
  },
};

export interface MockNotebookBundle {
  notebook: Notebook;
  versions: Version[];
  cellsByVersion: Record<string, Cell[]>;
  analyses: Analysis[];
  issuesByAnalysis: Record<string, Issue[]>;
  repairsByAnalysis: Record<string, Repair[]>;
  executions: Execution[];
  verifications: Verification[];
  reports: Report[];
}

export const mockNotebook: Notebook = {
  notebook_id: 'nb-04-hardcoded-path',
  filename: '04_hardcoded_path_churn.ipynb',
  original_version_id: 'ver-04-v1',
  current_version_id: 'ver-04-v1',
  total_cells: 5,
  code_cells: 4,
  markdown_cells: 1,
  created_at: '2026-12-13T09:15:00Z',
  files: [
    {
      file_id: 'file-sales-csv',
      relative_path: 'data/sales_2025.csv',
      size_bytes: 48240,
      sha256: '4a7d1ed414474e4033ac29ccb8653d9b4a7d1ed414474e4033ac29ccb8653d9b',
    },
    {
      file_id: 'file-req-txt',
      relative_path: 'requirements.txt',
      size_bytes: 128,
      sha256: '8f14e45fceea167a5a36dedd4bea25438f14e45fceea167a5a36dedd4bea2543',
    },
  ],
};

export const mockJobQueued: Job = {
  job_id: 'j1',
  status: 'queued',
  stage: 'queued',
  result: null,
  error: null,
};

const v1CellsHardcoded: Cell[] = [
  {
    cell_id: 'c-04-0',
    cell_index: 0,
    cell_type: 'markdown',
    source:
      '# Customer Churn Baseline Model\nLoads local transaction export, trains a RandomForest classifier, and logs validation accuracy.',
    execution_count: null,
    saved_outputs: [],
  },
  {
    cell_id: 'c-04-1',
    cell_index: 1,
    cell_type: 'code',
    source:
      'import pandas as pd\nimport numpy as np\nfrom sklearn.model_selection import train_test_split\nfrom sklearn.ensemble import RandomForestClassifier\nfrom sklearn.metrics import accuracy_score',
    execution_count: 1,
    saved_outputs: [],
  },
  {
    cell_id: 'c-04-2',
    cell_index: 2,
    cell_type: 'code',
    source:
      'df = pd.read_csv(r"C:\\Users\\researcher\\Desktop\\sales_2025.csv")\nprint(f"Loaded {len(df)} rows")',
    execution_count: 2,
    saved_outputs: [
      {
        output_type: 'stream',
        name: 'stdout',
        text: 'Loaded 1420 rows\n',
      },
    ],
  },
  {
    cell_id: 'c-04-3',
    cell_index: 3,
    cell_type: 'code',
    source:
      'X = df[["tenure_months", "monthly_spend", "support_tickets"]]\ny = df["churned"]\nX_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2)',
    execution_count: 3,
    saved_outputs: [],
  },
  {
    cell_id: 'c-04-4',
    cell_index: 4,
    cell_type: 'code',
    source:
      'clf = RandomForestClassifier(n_estimators=100)\nclf.fit(X_train, y_train)\nacc = accuracy_score(y_test, clf.predict(X_test))\nprint(f"Validation accuracy: {acc:.3f}")',
    execution_count: 4,
    saved_outputs: [
      {
        output_type: 'stream',
        name: 'stdout',
        text: 'Validation accuracy: 0.912\n',
      },
    ],
  },
];

const baselineExecHardcoded: Execution = {
  execution_id: 'exec-04-baseline',
  version_id: 'ver-04-v1',
  status: 'failed',
  duration_ms: 1420,
  total_code_cells: 4,
  completed_code_cells: 1,
  failed_cell_id: 'c-04-2',
  error:
    "FileNotFoundError: [Errno 2] No such file or directory: 'C:\\Users\\researcher\\Desktop\\sales_2025.csv'",
  cells: [
    { cell_id: 'c-04-1', status: 'passed', duration_ms: 680, error: null, output_excerpt: null },
    {
      cell_id: 'c-04-2',
      status: 'failed',
      duration_ms: 45,
      error:
        "FileNotFoundError: [Errno 2] No such file or directory: 'C:\\Users\\researcher\\Desktop\\sales_2025.csv'",
      output_excerpt: null,
    },
    { cell_id: 'c-04-3', status: 'not_run', duration_ms: null, error: null, output_excerpt: null },
    { cell_id: 'c-04-4', status: 'not_run', duration_ms: null, error: null, output_excerpt: null },
  ],
  environment: mockSandboxEnvironment,
};

const analysisHardcoded: Analysis = {
  analysis_id: 'ana-04-1',
  version_id: 'ver-04-v1',
  baseline_execution_id: 'exec-04-baseline',
  ai_status: 'completed',
  warnings: [],
};

const issuesHardcoded: Issue[] = [
  {
    issue_id: 'iss-04-path',
    analysis_id: 'ana-04-1',
    version_id: 'ver-04-v1',
    category: 'hardcoded_path',
    cell_id: 'c-04-2',
    cell_index: 2,
    severity: 'high',
    status: 'confirmed_failure',
    source: 'runtime',
    message: 'Machine-specific Windows path failed in clean Linux sandbox',
    evidence: [
      'Static AST literal string match: r"C:\\Users\\researcher\\Desktop\\sales_2025.csv"',
      "Runtime FileNotFoundError in Cell #3: [Errno 2] No such file or directory: 'C:\\Users\\researcher\\Desktop\\sales_2025.csv'",
    ],
    explanation:
      'The notebook references a local Windows Desktop directory. An uploaded resource matching the basename is staged at data/sales_2025.csv.',
    repair_ids: ['rep-04-path'],
  },
  {
    issue_id: 'iss-04-seed',
    analysis_id: 'ana-04-1',
    version_id: 'ver-04-v1',
    category: 'randomness',
    cell_id: 'c-04-3',
    cell_index: 3,
    severity: 'medium',
    status: 'potential',
    source: 'static',
    message: 'Unseeded train_test_split may produce different splits across runs',
    evidence: [
      'AST call train_test_split(X, y, test_size=0.2) without random_state keyword argument',
    ],
    explanation:
      'Setting an explicit random_state makes the data split deterministic across independent executions. Confirm whether seed 42 matches your protocol.',
    repair_ids: ['rep-04-seed'],
  },
];

const repairsHardcoded: Repair[] = [
  {
    repair_id: 'rep-04-path',
    issue_id: 'iss-04-path',
    version_id: 'ver-04-v1',
    operations: [
      {
        op: 'replace_cell',
        cell_id: 'c-04-2',
        expected_source_sha256: 'sha256-c-04-2-v1',
        replacement_source:
          'df = pd.read_csv("data/sales_2025.csv")\nprint(f"Loaded {len(df)} rows")',
      },
    ],
    explanation:
      'Replace the machine-specific Windows Desktop path with the staged sandbox resource path "data/sales_2025.csv".',
    assumptions: [
      'Uploaded file data/sales_2025.csv is the intended dataset for this experiment.',
    ],
    decision: 'pending',
    applied_version_id: null,
  },
  {
    repair_id: 'rep-04-seed',
    issue_id: 'iss-04-seed',
    version_id: 'ver-04-v1',
    operations: [
      {
        op: 'replace_cell',
        cell_id: 'c-04-3',
        expected_source_sha256: 'sha256-c-04-3-v1',
        replacement_source:
          'X = df[["tenure_months", "monthly_spend", "support_tickets"]]\ny = df["churned"]\nX_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)',
      },
    ],
    explanation:
      'Add random_state=42 to train_test_split so train/test partitioning is repeatable across runs.',
    assumptions: [
      'Seed value 42 is acceptable; edit if your experiment specifies a different seed.',
    ],
    decision: 'pending',
    applied_version_id: null,
  },
];

const wrongOrderNotebook: Notebook = {
  notebook_id: 'nb-03-wrong-order',
  filename: '03_wrong_order_pipeline.ipynb',
  original_version_id: 'ver-03-v1',
  current_version_id: 'ver-03-v1',
  total_cells: 4,
  code_cells: 3,
  markdown_cells: 1,
  created_at: '2026-12-13T08:40:00Z',
  files: [],
};

const wrongOrderCells: Cell[] = [
  {
    cell_id: 'c-03-0',
    cell_index: 0,
    cell_type: 'markdown',
    source: '# Iris Classification (Out-of-Order Execution)',
    execution_count: null,
    saved_outputs: [],
  },
  {
    cell_id: 'c-03-1',
    cell_index: 1,
    cell_type: 'code',
    source:
      'from sklearn.datasets import load_iris\nfrom sklearn.model_selection import train_test_split\nfrom sklearn.linear_model import LogisticRegression\niris = load_iris()',
    execution_count: 1,
    saved_outputs: [],
  },
  {
    cell_id: 'c-03-2',
    cell_index: 2,
    cell_type: 'code',
    source:
      'model = LogisticRegression(max_iter=200)\nmodel.fit(X_train, y_train)\nprint("Train score:", model.score(X_test, y_test))',
    execution_count: 5,
    saved_outputs: [
      { output_type: 'stream', name: 'stdout', text: 'Train score: 0.967\n' },
    ],
  },
  {
    cell_id: 'c-03-3',
    cell_index: 3,
    cell_type: 'code',
    source:
      'X_train, X_test, y_train, y_test = train_test_split(iris.data, iris.target, test_size=0.25, random_state=7)',
    execution_count: 2,
    saved_outputs: [],
  },
];

const missingDepNotebook: Notebook = {
  notebook_id: 'nb-05-missing-dep',
  filename: '05_missing_dependency_xgb.ipynb',
  original_version_id: 'ver-05-v1',
  current_version_id: 'ver-05-v1',
  total_cells: 3,
  code_cells: 2,
  markdown_cells: 1,
  created_at: '2026-12-13T07:55:00Z',
  files: [],
};

const missingDepCells: Cell[] = [
  {
    cell_id: 'c-05-0',
    cell_index: 0,
    cell_type: 'markdown',
    source: '# Gradient Boosting Benchmark\nRequires xgboost (not included in pinned CPU sandbox image).',
    execution_count: null,
    saved_outputs: [],
  },
  {
    cell_id: 'c-05-1',
    cell_index: 1,
    cell_type: 'code',
    source: 'import xgboost as xgb\nimport numpy as np\nprint(xgb.__version__)',
    execution_count: 1,
    saved_outputs: [{ output_type: 'stream', name: 'stdout', text: '2.1.1\n' }],
  },
  {
    cell_id: 'c-05-2',
    cell_index: 2,
    cell_type: 'code',
    source: 'X = np.random.randn(20, 4)\ny = (X[:, 0] > 0).astype(int)\nmodel = xgb.XGBClassifier().fit(X, y)',
    execution_count: 2,
    saved_outputs: [],
  },
];

export const INITIAL_MOCK_BUNDLES: MockNotebookBundle[] = [
  {
    notebook: mockNotebook,
    versions: [
      {
        version_id: 'ver-04-v1',
        notebook_id: 'nb-04-hardcoded-path',
        parent_version_id: null,
        sha256: 'a8f5f167f44f4964e6c998dee827110ca8f5f167f44f4964e6c998dee827110c',
        created_at: '2026-12-13T09:15:00Z',
      },
    ],
    cellsByVersion: {
      'ver-04-v1': v1CellsHardcoded,
    },
    analyses: [analysisHardcoded],
    issuesByAnalysis: {
      'ana-04-1': issuesHardcoded,
    },
    repairsByAnalysis: {
      'ana-04-1': repairsHardcoded,
    },
    executions: [baselineExecHardcoded],
    verifications: [],
    reports: [],
  },
  {
    notebook: wrongOrderNotebook,
    versions: [
      {
        version_id: 'ver-03-v1',
        notebook_id: 'nb-03-wrong-order',
        parent_version_id: null,
        sha256: 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
        created_at: '2026-12-13T08:40:00Z',
      },
    ],
    cellsByVersion: {
      'ver-03-v1': wrongOrderCells,
    },
    analyses: [
      {
        analysis_id: 'ana-03-1',
        version_id: 'ver-03-v1',
        baseline_execution_id: 'exec-03-baseline',
        ai_status: 'completed',
        warnings: [],
      },
    ],
    issuesByAnalysis: {
      'ana-03-1': [
        {
          issue_id: 'iss-03-order',
          analysis_id: 'ana-03-1',
          version_id: 'ver-03-v1',
          category: 'execution_order',
          cell_id: 'c-03-2',
          cell_index: 2,
          severity: 'high',
          status: 'confirmed_failure',
          source: 'runtime',
          message: 'X_train and y_train used in Cell #3 before definition in Cell #4',
          evidence: [
            'Static AST def-use: X_train, y_train referenced in Cell #3 prior to Cell #4 assignment',
            'Saved execution_count non-monotonic: Cell #3 [5] executed after Cell #4 [2]',
            "Runtime NameError in Cell #3: name 'X_train' is not defined",
          ],
          explanation:
            'Cell #4 defines X_train and y_train via train_test_split, but sits below Cell #3 which fits LogisticRegression.',
          repair_ids: ['rep-03-move'],
        },
      ],
    },
    repairsByAnalysis: {
      'ana-03-1': [
        {
          repair_id: 'rep-03-move',
          issue_id: 'iss-03-order',
          version_id: 'ver-03-v1',
          operations: [
            {
              op: 'move_cell',
              cell_id: 'c-03-3',
              before_cell_id: 'c-03-2',
              expected_source_sha256: 'sha256-c-03-3-v1',
            },
          ],
          explanation:
            'Move Cell #4 (train_test_split) directly before Cell #3 (model.fit) so X_train and y_train are defined in top-to-bottom Run All order.',
          assumptions: ['No hidden mutations occur between cells #2 and #4.'],
          decision: 'pending',
          applied_version_id: null,
        },
      ],
    },
    executions: [
      {
        execution_id: 'exec-03-baseline',
        version_id: 'ver-03-v1',
        status: 'failed',
        duration_ms: 910,
        total_code_cells: 3,
        completed_code_cells: 1,
        failed_cell_id: 'c-03-2',
        error: "NameError: name 'X_train' is not defined",
        cells: [
          { cell_id: 'c-03-1', status: 'passed', duration_ms: 520, error: null, output_excerpt: null },
          {
            cell_id: 'c-03-2',
            status: 'failed',
            duration_ms: 15,
            error: "NameError: name 'X_train' is not defined",
            output_excerpt: null,
          },
          { cell_id: 'c-03-3', status: 'not_run', duration_ms: null, error: null, output_excerpt: null },
        ],
        environment: mockSandboxEnvironment,
      },
    ],
    verifications: [],
    reports: [],
  },
  {
    notebook: missingDepNotebook,
    versions: [
      {
        version_id: 'ver-05-v1',
        notebook_id: 'nb-05-missing-dep',
        parent_version_id: null,
        sha256: '9b74c9897bac770ffc029102a200c5de9b74c9897bac770ffc029102a200c5de',
        created_at: '2026-12-13T07:55:00Z',
      },
    ],
    cellsByVersion: {
      'ver-05-v1': missingDepCells,
    },
    analyses: [
      {
        analysis_id: 'ana-05-1',
        version_id: 'ver-05-v1',
        baseline_execution_id: 'exec-05-baseline',
        ai_status: 'completed',
        warnings: [
          'Package "xgboost" is absent from sandbox image notebookguard-sandbox:dev; automatic model substitution is disabled.',
        ],
      },
    ],
    issuesByAnalysis: {
      'ana-05-1': [
        {
          issue_id: 'iss-05-dep',
          analysis_id: 'ana-05-1',
          version_id: 'ver-05-v1',
          category: 'missing_dependency',
          cell_id: 'c-05-1',
          cell_index: 1,
          severity: 'high',
          status: 'confirmed_failure',
          source: 'runtime',
          message: 'Package "xgboost" is not installed in the pinned sandbox environment',
          evidence: [
            'Import inventory: xgboost not found in notebookguard-sandbox:dev',
            "Runtime ModuleNotFoundError in Cell #2: No module named 'xgboost'",
          ],
          explanation:
            'NotebookGuard does not install arbitrary packages at runtime or silently replace XGBClassifier with another algorithm. Add xgboost to a reviewed sandbox profile or adjust the notebook manually.',
          repair_ids: [],
        },
      ],
    },
    repairsByAnalysis: {
      'ana-05-1': [],
    },
    executions: [
      {
        execution_id: 'exec-05-baseline',
        version_id: 'ver-05-v1',
        status: 'failed',
        duration_ms: 410,
        total_code_cells: 2,
        completed_code_cells: 0,
        failed_cell_id: 'c-05-1',
        error: "ModuleNotFoundError: No module named 'xgboost'",
        cells: [
          {
            cell_id: 'c-05-1',
            status: 'failed',
            duration_ms: 35,
            error: "ModuleNotFoundError: No module named 'xgboost'",
            output_excerpt: null,
          },
          { cell_id: 'c-05-2', status: 'not_run', duration_ms: null, error: null, output_excerpt: null },
        ],
        environment: mockSandboxEnvironment,
      },
    ],
    verifications: [],
    reports: [],
  },
];

export type {
  Analysis,
  Cell,
  Execution,
  Issue,
  Job,
  Notebook,
  NotebookHistory,
  Repair,
  Report,
  Verification,
  Version,
};
