(() => {
  'use strict';

  const STORAGE_KEY = 'sih-demo-students-v2';
  const AUDIT_KEY = 'sih-demo-audit-v1';
  const records = [
    { studentRef: 'SIH-DEMO-001', apaarId: '•••• •••• 4821', institution: 'National Institute of Technology, Jaipur', course: 'B.Tech · Computer Science', displayName: 'Demo Learner 001', ageBand: '18–20', studyLevel: 'Undergraduate', demoEmail: '', demoMobile: '', demoDate: '', status: 'valid' },
    { studentRef: 'SIH-DEMO-002', apaarId: '•••• •••• 1956', institution: 'Institute of Engineering & Technology, Lucknow', course: 'B.Tech · Information Technology', displayName: 'Demo Learner 002', ageBand: '21–23', studyLevel: 'Undergraduate', demoEmail: 'LEARNER002@EXAMPLE.TEST', demoMobile: '', demoDate: '', status: 'pending' },
    { studentRef: 'SIH-DEMO-003', apaarId: '•••• •••• 7304', institution: ' Government Engineering College, Pune ', course: 'B.E. · Mechanical Engineering', displayName: 'Demo Learner 003', ageBand: '18–20', studyLevel: 'Undergraduate', demoEmail: '', demoMobile: '', demoDate: '', status: 'error' },
    { studentRef: 'SIH-DEMO-004', apaarId: '•••• •••• 8642', institution: 'National Institute of Technology, Jaipur', course: '', displayName: 'Demo Learner 004', ageBand: '21–23', studyLevel: 'Postgraduate', demoEmail: '', demoMobile: '', demoDate: '', status: 'error' },
    { studentRef: 'SIH-DEMO-005', apaarId: '•••• •••• 3187', institution: 'Delhi Technological University', course: 'B.Tech · Electrical Engineering', displayName: '', ageBand: '18–20', studyLevel: 'Undergraduate', demoEmail: '', demoMobile: '', demoDate: '', status: 'pending' },
    { studentRef: 'SIH-DEMO-006', apaarId: '•••• •••• 5063', institution: 'Government Engineering College, Pune', course: 'B.Tech · Civil Engineering', displayName: 'Demo Learner 006', ageBand: '21–23', studyLevel: 'Undergraduate', demoEmail: '', demoMobile: '', demoDate: '', status: 'valid' },
    { studentRef: 'SIH-DEMO-007', apaarId: '•••• •••• 4821', institution: 'Institute of Engineering & Technology, Lucknow', course: 'BCA · Software Applications', displayName: 'Demo Learner 007', ageBand: '18–20', studyLevel: 'Undergraduate', demoEmail: '', demoMobile: '', demoDate: '', status: 'valid' },
    { studentRef: 'SIH-DEMO-008', apaarId: '•••• •••• 2679', institution: 'Delhi Technological University', course: 'M.Tech · Artificial Intelligence', displayName: 'Demo Learner 008', ageBand: '21–23', studyLevel: 'Postgraduate', demoEmail: '', demoMobile: '', demoDate: '', status: 'valid' }
  ];

  function read() {
    let stored;
    try {
      stored = localStorage.getItem(STORAGE_KEY);
    } catch (error) {
      throw new Error(`Demo records could not be read from this browser: ${error.message}`);
    }
    if (!stored) return records.map((record) => ({ ...record }));
    let parsed;
    try {
      parsed = JSON.parse(stored);
    } catch (error) {
      throw new Error(`Saved demo records are not readable JSON: ${error.message}`);
    }
    if (!Array.isArray(parsed) || parsed.some((record) =>
      !record || typeof (record.studentRef || record.id) !== 'string' ||
      typeof (record.apaarId || record.apaar) !== 'string' ||
      typeof record.institution !== 'string' || typeof record.course !== 'string' ||
      !['valid', 'pending', 'error', 'verified'].includes(record.status)
    )) {
      throw new Error('Saved demo records have an invalid format. Clear the "sih-demo-students-v2" browser storage entry to restore sample data.');
    }
    return parsed.map((record) => ({
      ...record,
      studentRef: record.studentRef || record.id,
      apaarId: record.apaarId || record.apaar,
      displayName: record.displayName !== undefined && record.displayName !== null
        ? record.displayName
        : record.name || `Demo Learner ${String(record.studentRef || record.id).slice(-3)}`,
      ageBand: record.ageBand || '18–20',
      studyLevel: record.studyLevel || 'Undergraduate',
      demoEmail: record.demoEmail || '',
      demoMobile: record.demoMobile || '',
      demoDate: record.demoDate || '',
      status: record.status === 'verified' ? 'valid' : record.status
    }));
  }

  function write(nextRecords) {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(nextRecords));
    } catch (error) {
      throw new Error(`Demo records could not be saved in this browser: ${error.message}`);
    }
    window.dispatchEvent(new CustomEvent('sih-demo-records-updated'));
  }

  function reset() {
    const initial = records.map((record) => ({ ...record }));
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(initial));
    } catch (error) {
      throw new Error(`Demo data could not be reset in this browser: ${error.message}`);
    }
    window.dispatchEvent(new CustomEvent('sih-demo-records-updated'));
    return initial;
  }

  function readAudit() {
    let stored;
    try {
      stored = localStorage.getItem(AUDIT_KEY);
      if (!stored) return [];
      const entries = JSON.parse(stored);
      if (!Array.isArray(entries) || entries.some((entry) =>
        !entry || typeof entry.reference !== 'string' || typeof entry.action !== 'string' ||
        typeof entry.timestamp !== 'string' || !Array.isArray(entry.fields)
      )) throw new Error('Audit history has an invalid format.');
      return entries;
    } catch (error) {
      throw new Error(`Demo audit history could not be read: ${error.message}`);
    }
  }

  function logChange(reference, action, fields = [], metadata = {}) {
    const history = readAudit();
    history.unshift({ reference, action, timestamp: new Date().toISOString(), fields: [...new Set(fields)], ...metadata });
    try {
      localStorage.setItem(AUDIT_KEY, JSON.stringify(history.slice(0, 100)));
    } catch (error) {
      throw new Error(`Demo audit history could not be saved: ${error.message}`);
    }
    window.dispatchEvent(new CustomEvent('sih-demo-audit-updated'));
  }

  function correctionSuggestions(nextRecords = read()) {
    const suggestions = [];
    const addSuggestion = (suggestion) => {
      const correctionId = JSON.stringify([suggestion.studentRef, suggestion.field, suggestion.kind, suggestion.original]);
      suggestions.push({ ...suggestion, correctionId });
    };
    const textFields = [
      ['institution', 'Institution', 'Institution formatting'],
      ['course', 'Course', 'Course formatting']
    ];
    nextRecords.forEach((record) => {
      textFields.forEach(([field, fieldLabel, rule]) => {
        const original = String(record[field] || '');
        const proposed = original.trim().replace(/\s{2,}/g, ' ')
          .replace(/\s*·\s*/g, ' · ');
        if (original !== proposed) {
          addSuggestion({
            studentRef: record.studentRef, field, fieldLabel, original, proposed,
            kind: 'formatting', risk: 'Low', status: 'pending',
            reason: 'Normalize surrounding and repeated spacing without changing the institutional wording.',
            validationRule: rule
          });
        }
      });
      const email = String(record.demoEmail || '');
      const normalizedEmail = email.trim().toLocaleLowerCase();
      if (email && email !== normalizedEmail) {
        addSuggestion({
          studentRef: record.studentRef, field: 'demoEmail', fieldLabel: 'Optional demo email',
          original: email, proposed: normalizedEmail, kind: 'email-normalization',
          risk: 'Low', status: 'pending',
          reason: 'Trim surrounding spaces and use lowercase for the optional email format.',
          validationRule: 'Optional demo email format'
        });
      }
      if (!String(record.displayName || '').trim()) {
        addSuggestion({
          studentRef: record.studentRef, field: 'displayName', fieldLabel: 'Fictional display name',
          original: String(record.displayName || ''), proposed: 'No suggestion — verify the source',
          kind: 'missing-sensitive', risk: 'High', status: 'manual-review',
          reason: 'A required name is missing. No personal information is inferred or invented; verify against an authorized source.',
          validationRule: 'Required fictional display name'
        });
      }
    });
    assessAll(nextRecords).duplicates.forEach((duplicate) => {
      duplicate.refs.forEach((studentRef) => {
        const record = nextRecords.find((candidate) => candidate.studentRef === studentRef);
        if (!record) return;
        addSuggestion({
          studentRef, field: duplicate.field,
          fieldLabel: duplicate.field === 'apaarId' ? 'Masked demo identifier' : 'Student reference',
          original: String(record[duplicate.field] || ''),
          proposed: 'No automatic change — compare matching records',
          kind: 'duplicate', risk: 'High', status: 'manual-review',
          reason: `Possible duplicate identifier. Compare ${duplicate.refs.join(', ')}; records are never merged or changed automatically.`,
          validationRule: 'Unique demo identifier check'
        });
      });
    });
    return suggestions;
  }

  function correctionStatuses() {
    const latest = new Map();
    readAudit().forEach((entry) => {
      if (entry.correctionId && entry.reviewStatus && !latest.has(entry.correctionId)) {
        latest.set(entry.correctionId, entry.reviewStatus);
      }
    });
    return latest;
  }

  function logCorrection({ correctionId, reference, field, action, reviewStatus, reason, previousValue, updatedValue }) {
    if (!correctionId || !reference || !field || !action || !reviewStatus || !reason) {
      throw new Error('Correction history is missing required review details.');
    }
    const metadata = { correctionId, reviewStatus, reason };
    if (previousValue !== undefined) metadata.previousValue = previousValue;
    if (updatedValue !== undefined) metadata.updatedValue = updatedValue;
    logChange(reference, action, [field], metadata);
  }

  function issuesFor(record) {
    const issues = [];
    const required = [
      ['studentRef', 'Student reference'],
      ['apaarId', 'Masked demo identifier'],
      ['displayName', 'Fictional display name'],
      ['ageBand', 'Age band'],
      ['studyLevel', 'Study level'],
      ['institution', 'Institution'],
      ['course', 'Course']
    ];
    required.forEach(([key, label]) => {
      if (!record[key] || !record[key].trim()) {
        issues.push({ field: key, fieldLabel: label, reason: 'This required field is missing or blank.', severity: 'Error', category: 'error', action: 'Complete the required field using fictional demo data; do not guess identity details.' });
      } else if (record[key] !== record[key].trim()) {
        issues.push({ field: key, fieldLabel: label, reason: 'Leading or trailing spaces were detected.', severity: 'Warning', category: 'warning', action: 'Review the field and remove surrounding spaces only if appropriate.' });
      }
    });
    if (record.studentRef && record.studentRef.trim() && !/^SIH-DEMO-\d{3}$/.test(record.studentRef.trim())) {
      issues.push({ field: 'studentRef', fieldLabel: 'Student reference', reason: 'The reference does not match the SIH-DEMO-### format.', severity: 'Error', category: 'error', action: 'Use a unique fictional reference in SIH-DEMO-### format.' });
    }
    if (record.apaarId && record.apaarId.trim() && !/^[•*]{4} [•*]{4} \d{4}$/.test(record.apaarId.trim())) {
      issues.push({ field: 'apaarId', fieldLabel: 'Masked demo identifier', reason: 'The value does not match the masked fictional demo format.', severity: 'Error', category: 'error', action: 'Use only a masked fictional placeholder; never generate or enter a real APAAR ID.' });
    }
    if (record.ageBand && !['Under 18', '18–20', '21–23', '24+'].includes(record.ageBand)) {
      issues.push({ field: 'ageBand', fieldLabel: 'Age band', reason: 'This value is not one of the permitted demo age bands.', severity: 'Error', category: 'error', action: 'Choose a permitted demo age band from the record form.' });
    }
    if (record.studyLevel && !['Secondary', 'Undergraduate', 'Postgraduate', 'Other'].includes(record.studyLevel)) {
      issues.push({ field: 'studyLevel', fieldLabel: 'Study level', reason: 'This value is not a permitted demo study level.', severity: 'Error', category: 'error', action: 'Choose a permitted demo study level from the record form.' });
    }
    if (record.demoEmail && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(record.demoEmail.trim())) {
      issues.push({ field: 'demoEmail', fieldLabel: 'Demo email', reason: 'The optional email does not match a basic email format.', severity: 'Error', category: 'error', action: 'Correct the fictional example email or leave this optional field blank.' });
    }
    if (record.demoMobile && !/^[6-9]\d{9}$/.test(record.demoMobile.trim())) {
      issues.push({ field: 'demoMobile', fieldLabel: 'Demo mobile', reason: 'The optional mobile value must use the 10-digit demo format beginning with 6–9.', severity: 'Error', category: 'error', action: 'Correct the fictional test value or leave this optional field blank; never use a real number.' });
    }
    if (record.demoDate && !isRealIsoDate(record.demoDate)) {
      issues.push({ field: 'demoDate', fieldLabel: 'Demo date', reason: 'The optional date is invalid or is not a real calendar date in YYYY-MM-DD format.', severity: 'Error', category: 'error', action: 'Enter a real calendar date in YYYY-MM-DD format or leave it blank.' });
    }
    return issues;
  }

  function isRealIsoDate(value) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
    const [year, month, day] = value.split('-').map(Number);
    const date = new Date(Date.UTC(year, month - 1, day));
    return date.getUTCFullYear() === year && date.getUTCMonth() === month - 1 && date.getUTCDate() === day;
  }

  function assessAll(nextRecords = read()) {
    const findings = [];
    nextRecords.forEach((record, recordIndex) => {
      issuesFor(record).forEach((issue) => findings.push({
        ...issue,
        studentRef: record.studentRef,
        relatedRefs: [record.studentRef],
        recordIndex
      }));
    });
    const duplicateGroups = new Map();
    ['studentRef', 'apaarId'].forEach((field) => {
      const groups = new Map();
      nextRecords.forEach((record, recordIndex) => {
        const value = String(record[field] || '').trim().toLocaleLowerCase();
        if (!value) return;
        if (!groups.has(value)) groups.set(value, []);
        groups.get(value).push({ record, recordIndex });
      });
      groups.forEach((matches, value) => {
        if (matches.length < 2) return;
        const refs = matches.map(({ record }) => record.studentRef);
        duplicateGroups.set(`${field}:${value}`, { field, value, refs });
        matches.forEach(({ record, recordIndex }, matchIndex) => findings.push({
          studentRef: record.studentRef,
          field,
          fieldLabel: field === 'apaarId' ? 'Masked demo identifier' : 'Student reference',
          reason: `This demo identifier is also present on ${refs.filter((reference, index) => index !== matchIndex).join(', ')}. Compare all matching fictional records; no automatic merge is performed.`,
          severity: 'Manual Review',
          category: 'manual-review',
          action: 'Open each matching record and review manually. Do not merge, delete, or overwrite automatically.',
          relatedRefs: refs,
          recordIndex
        }));
      });
    });
    const byRecord = new Map(nextRecords.map((record, index) => [index, []]));
    findings.forEach((finding) => {
      if (byRecord.has(finding.recordIndex)) byRecord.get(finding.recordIndex).push(finding);
    });
    const recordQuality = nextRecords.map((record, index) => {
      const issues = byRecord.get(index) || [];
      return {
        record,
        issues,
        quality: issues.some((issue) => issue.category === 'error') ? 'error'
          : issues.some((issue) => issue.category === 'manual-review') ? 'manual-review'
            : issues.some((issue) => issue.category === 'warning') ? 'warning' : 'valid'
      };
    });
    const recordsWith = (category) => recordQuality.filter((item) =>
      item.issues.some((issue) => issue.category === category)
    ).length;
    return {
      findings,
      records: recordQuality,
      duplicates: [...duplicateGroups.values()],
      counts: {
        total: nextRecords.length,
        valid: recordQuality.filter((item) => item.issues.length === 0).length,
        errors: recordsWith('error'),
        warnings: recordsWith('warning'),
        manualReview: recordsWith('manual-review'),
        duplicateIdentifiers: duplicateGroups.size
      }
    };
  }

  function validateAll(nextRecords = read()) {
    const assessment = assessAll(nextRecords);
    const checked = assessment.records.map(({ record, quality }) => ({
      ...record,
      status: quality === 'error' ? 'error'
        : quality === 'manual-review' || record.status === 'pending' ? 'pending' : 'valid'
    }));
    write(checked);
    return { records: checked, report: assessAll(checked) };
  }

  window.SIHDemoData = Object.freeze({
    read, write, reset, readAudit, logChange, logCorrection, correctionStatuses,
    correctionSuggestions, issuesFor, assessAll, validateAll
  });
})();
