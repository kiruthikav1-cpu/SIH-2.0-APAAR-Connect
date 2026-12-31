(() => {
  'use strict';

  const data = window.SIHDemoData;
  const page = document.body.dataset.page;
  const $ = (selector) => document.querySelector(selector);
  const $$ = (selector) => [...document.querySelectorAll(selector)];
  const statusText = { valid: 'Valid', pending: 'Pending', error: 'Error' };
  let students = [];
  let currentPage = 1;
  let pageSize = 5;
  let searchTerm = '';
  let statusFilter = 'all';
  let sortField = 'studentRef';
  let sortDirection = 'ascending';
  let selectedStudentRef = null;
  let qualityFilter = 'all';
  let qualitySearch = '';
  let qualityPage = 1;
  const qualityPageSize = 8;
  let correctionFilter = 'pending';
  let correctionSearch = '';
  let correctionSort = 'studentRef';
  let correctionDirection = 'ascending';
  let latestUploadReport = null;

  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, (character) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
    })[character]);
  }

  function statusBadge(status) {
    return `<span class="status-badge status-${status === 'valid' ? 'verified' : status === 'error' ? 'error' : 'pending'}">${statusText[status] || 'Pending'}</span>`;
  }

  function showToast(message, type = 'success') {
    const region = $('#toast-region');
    if (!region) return;
    const toast = document.createElement('div');
    toast.className = `toast ${type === 'error' ? 'toast-error' : ''}`;
    toast.textContent = message;
    region.append(toast);
    window.setTimeout(() => toast.remove(), 4000);
  }

  function showAppError(message) {
    const error = $('#app-error');
    if (!error) return;
    error.textContent = message;
    error.classList.remove('hidden');
  }

  function refreshRecords() {
    try {
      students = data.read();
      renderPage();
      const error = $('#app-error');
      if (error) error.classList.add('hidden');
    } catch (error) {
      console.error('Unable to load shared demo records:', error);
      showAppError(error.message);
    }
  }

  function getCounts() {
    const counts = students.reduce((result, student) => {
      result[student.status] += 1;
      return result;
    }, { valid: 0, pending: 0, error: 0 });
    if (data) {
      const quality = data.assessAll(students).counts;
      counts.valid = quality.valid;
      counts.error = quality.errors;
      counts.warning = quality.warnings;
      counts.manualReview = quality.manualReview;
    }
    return counts;
  }

  function renderDashboard() {
    const counts = getCounts();
    const total = students.length;
    $('#total-count').textContent = total;
    $('#valid-count').textContent = counts.valid;
    $('#pending-count').textContent = counts.pending;
    $('#error-count').textContent = counts.error;
    $('#activity-total').textContent = total;
    $('#legend-valid').textContent = counts.valid;
    $('#legend-pending').textContent = counts.pending;
    $('#legend-error').textContent = counts.error;
    $('#records-nav-count').textContent = String(total).padStart(2, '0');
    $('#progress-valid').style.width = `${total ? counts.valid / total * 100 : 0}%`;
    $('#progress-pending').style.width = `${total ? counts.pending / total * 100 : 0}%`;
    $('#progress-error').style.width = `${total ? counts.error / total * 100 : 0}%`;
    const recent = [...students].slice(0, 5);
    $('#dashboard-records').innerHTML = recent.map((student) => `
      <tr>
        <td><span class="student-id">${escapeHtml(student.studentRef)}</span></td>
        <td><span class="institution-cell" title="${escapeHtml(student.institution)}">${escapeHtml(student.institution || '—')}</span></td>
        <td>${statusBadge(student.status)}</td>
        <td><a class="detail-link" href="students.html?student=${encodeURIComponent(student.studentRef)}">View</a></td>
      </tr>`).join('');
    $('#dashboard-record-summary').textContent = `Showing ${recent.length} of ${total} records`;
    loadAdmissionMonitoring();
  }

  async function loadDashboardSummary() {
    const error = $('#database-summary-error');
    if (!error) return;
    try {
      const [response, healthResponse] = await Promise.all([
        fetch('/api/dashboard-summary'),
        fetch('/api/health')
      ]);
      const summary = await response.json();
      const health = await healthResponse.json();
      if (!response.ok) throw new Error(summary.error || 'Could not load live database metrics.');
      if (!healthResponse.ok) throw new Error(health.error || 'Could not load the institution registry count.');
      $('#db-total-enrolments').textContent = summary.total_enrolments;
      $('#db-imported-enrolments').textContent = summary.imported_enrolments;
      $('#db-institutions').textContent = health.institution_count;
      $('#db-upload-errors').textContent = summary.uploaded_rows_with_errors;
      $('#db-upload-warnings').textContent = summary.uploaded_warning_only_rows;
      $('#db-intake-near').textContent = summary.intake_near_limit_groups;
      $('#db-intake-excess').textContent = summary.intake_possible_excess_groups;
      $('#db-conflicts').textContent = summary.unresolved_cross_institution_conflicts;
      $('#db-conflicts-pending').textContent = summary.conflicts_by_review_status.Pending || 0;
      $('#db-conflicts-clarification').textContent = summary.conflicts_by_review_status['Clarification Requested'] || 0;
      error.classList.add('hidden');
    } catch (loadError) {
      console.error('Unable to load central database dashboard metrics:', loadError);
      error.textContent = `${loadError.message} Start Flask and initialize the existing database with py database.py.`;
      error.classList.remove('hidden');
    }
  }

  function renderAdmissionMonitoring(monitoring) {
    const tbody = $('#admission-monitoring-rows');
    if (!tbody) return;
    $('#admission-threshold-note').textContent = `${monitoring.threshold_notice} Current near-limit threshold: ${monitoring.near_limit_percent}%. Counts include active enrolment records only; each stored record ID is counted once.`;
    $('#admission-threshold').value = monitoring.near_limit_percent;
    if (!monitoring.groups.length) {
      tbody.innerHTML = '<tr><td colspan="8">No intake limits or active enrolments are available.</td></tr>';
      return;
    }
    tbody.innerHTML = monitoring.groups.map((group) => {
      const statusClass = group.status === 'Possible Excess' ? 'excess'
        : group.status === 'Near Limit' ? 'near'
          : group.status === 'Within Limit' ? 'within' : 'unset';
      const otherCategories = Object.entries(group.seat_categories)
        .filter(([category]) => category !== 'REGULAR')
        .map(([category, details]) => {
          const ids = details.record_ids.map((recordId) =>
            `${escapeHtml(recordId)}${details.warning_record_ids.includes(recordId) ? ' <span class="severity-badge severity-warning">Warning</span>' : ''}`
          ).join(', ');
          return `${escapeHtml(category)}: ${escapeHtml(details.count)}<br><small class="admission-record-ids">${ids}</small>`;
        }).join('<br>') || 'None';
      return `<tr>
        <td>${escapeHtml(group.institution_name)}<br>${escapeHtml(group.programme)}<br>${escapeHtml(group.academic_year)}</td>
        <td>${escapeHtml(group.active_regular_enrolments)} / ${group.approved_regular_seats === null ? 'Not configured' : escapeHtml(group.approved_regular_seats)}</td>
        <td>${group.intake_used_percent === null ? 'Not configured' : `${escapeHtml(group.intake_used_percent)}%`}</td>
        <td>${group.remaining_regular_seats === null ? '—' : escapeHtml(group.remaining_regular_seats)}</td>
        <td>${escapeHtml(group.possible_excess)}</td>
        <td><span class="admission-status ${statusClass}">${escapeHtml(group.status)}</span></td>
        <td>${otherCategories}</td>
        <td class="admission-record-ids">${group.regular_record_ids.length ? group.regular_record_ids.map((recordId) => `${escapeHtml(recordId)}${(group.seat_categories.REGULAR?.warning_record_ids || []).includes(recordId) ? ' <span class="severity-badge severity-warning">Warning</span>' : ''}`).join('<br>') : 'None'}</td>
      </tr>`;
    }).join('');
    syncAdmissionLimitInput(monitoring.groups);
  }

  function syncAdmissionLimitInput(groups) {
    const institutionId = $('#admission-institution').value;
    const programme = $('#admission-programme').value.trim().toLocaleLowerCase();
    const academicYear = $('#admission-year').value.trim().toLocaleLowerCase();
    const group = groups.find((item) =>
      item.institution_id === institutionId &&
      item.programme.toLocaleLowerCase() === programme &&
      item.academic_year.toLocaleLowerCase() === academicYear
    );
    if (group && group.approved_regular_seats !== null) {
      $('#admission-limit').value = group.approved_regular_seats;
    } else $('#admission-limit').value = '';
  }

  async function loadAdmissionMonitoring() {
    const tbody = $('#admission-monitoring-rows');
    if (!tbody) return;
    const error = $('#admission-monitoring-error');
    try {
      const [monitoringResponse, institutionsResponse] = await Promise.all([
        fetch('/api/admission-monitoring'),
        fetch('/api/institutions')
      ]);
      const monitoring = await monitoringResponse.json();
      const institutions = await institutionsResponse.json();
      if (!monitoringResponse.ok) throw new Error(monitoring.error || 'Could not load admission monitoring.');
      if (!institutionsResponse.ok) throw new Error(institutions.error || 'Could not load colleges from the shared database.');
      const select = $('#admission-institution');
      const selectedInstitution = select.value;
      const uniqueInstitutions = new Map();
      institutions.forEach((institution) => uniqueInstitutions.set(institution.institution_id, institution.institution_name));
      select.replaceChildren(new Option('Select a college', ''));
      uniqueInstitutions.forEach((name, id) => select.add(new Option(name, id)));
      if (selectedInstitution && uniqueInstitutions.has(selectedInstitution)) select.value = selectedInstitution;
      else if (uniqueInstitutions.size) select.value = uniqueInstitutions.keys().next().value;
      renderAdmissionMonitoring(monitoring);
      error.classList.add('hidden');
    } catch (loadError) {
      console.error('Unable to load admission monitoring:', loadError);
      error.textContent = `${loadError.message} Run py database.py to apply the safe additive database setup.`;
      error.classList.remove('hidden');
      tbody.innerHTML = '<tr><td colspan="8">Live intake counts are unavailable.</td></tr>';
    }
  }

  async function saveAdmissionSettings(event) {
    event.preventDefault();
    const error = $('#admission-config-error');
    const form = event.currentTarget;
    const submit = form.querySelector('button[type="submit"]');
    error.classList.add('hidden');
    submit.disabled = true;
    try {
      const response = await fetch('/api/admission-monitoring/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(Object.fromEntries(new FormData(form).entries()))
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'Could not save fictional intake settings.');
      renderAdmissionMonitoring(result);
      showToast('Fictional regular intake settings saved.');
    } catch (saveError) {
      console.error('Unable to save admission monitoring settings:', saveError);
      error.textContent = saveError.message;
      error.classList.remove('hidden');
    } finally {
      submit.disabled = false;
    }
  }

  function renderConflictAlerts(alerts) {
      const tbody = $('#conflict-review-rows');
      if (!tbody) return;
      const counts = {
        Pending: 0,
        'Clarification Requested': 0,
        Legitimate: 0,
        'Confirmed Error': 0
      };
      alerts.forEach((alert) => {
        if (Object.hasOwn(counts, alert.decision)) counts[alert.decision] += 1;
      });
      $('#conflict-total').textContent = alerts.length;
      $('#conflict-pending').textContent = counts.Pending;
      $('#conflict-clarification').textContent = counts['Clarification Requested'];
      $('#conflict-legitimate').textContent = counts.Legitimate;
      $('#conflict-error').textContent = counts['Confirmed Error'];
      if (!alerts.length) {
        tbody.innerHTML = '<tr><td colspan="4">No cross-institution overlapping active enrolments found. This does not constitute official identity verification.</td></tr>';
        return;
      }
      const decisions = ['Pending', 'Clarification Requested', 'Legitimate', 'Confirmed Error'];
      tbody.innerHTML = alerts.map((alert) => `
        <tr data-conflict-row="${escapeHtml(alert.alert_id)}">
          <td><strong>${escapeHtml(alert.masked_simulated_id)}</strong><br>
            ${escapeHtml(alert.record_a_id)}<br>${escapeHtml(alert.record_b_id)}<br>
            <small>Alert ${escapeHtml(alert.alert_id)}</small>
          </td>
          <td>
            ${escapeHtml(alert.institution_a)} · ${escapeHtml(alert.programme_a)} · ${escapeHtml(alert.academic_year_a)}
            <br>${escapeHtml(alert.start_a)} to ${escapeHtml(alert.end_a || 'open-ended')}
            <br><strong>and</strong><br>
            ${escapeHtml(alert.institution_b)} · ${escapeHtml(alert.programme_b)} · ${escapeHtml(alert.academic_year_b)}
            <br>${escapeHtml(alert.start_b)} to ${escapeHtml(alert.end_b || 'open-ended')}
          </td>
          <td>${escapeHtml(alert.reason)}</td>
          <td>
            <label class="form-field">Decision
              <select data-conflict-decision="${escapeHtml(alert.alert_id)}">
                ${decisions.map((decision) => `<option value="${escapeHtml(decision)}"${decision === alert.decision ? ' selected' : ''}>${escapeHtml(decision)}</option>`).join('')}
              </select>
            </label>
            <label class="form-field conflict-note-label">Reviewer note
              <textarea data-conflict-note="${escapeHtml(alert.alert_id)}" maxlength="1000" rows="3" placeholder="Optional review note">${escapeHtml(alert.reviewer_note)}</textarea>
            </label>
            <button class="button button-secondary" type="button" data-save-conflict="${escapeHtml(alert.alert_id)}">Save review</button>
            ${alert.history.length ? `<details class="conflict-history"><summary>Review history (${alert.history.length})</summary>${alert.history.map((entry) => `<p><strong>${escapeHtml(entry.action)}</strong> · ${escapeHtml(entry.created_at)}${entry.reviewer_note ? `<br>${escapeHtml(entry.reviewer_note)}` : ''}</p>`).join('')}</details>` : ''}
          </td>
        </tr>`).join('');
    }

  async function loadConflictAlerts() {
      const tbody = $('#conflict-review-rows');
      if (!tbody) return;
      const error = $('#conflict-review-error');
      try {
        const response = await fetch('/api/conflicts');
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || 'Could not load cross-institution alerts.');
        renderConflictAlerts(result.alerts);
        error.classList.add('hidden');
      } catch (loadError) {
        console.error('Unable to load conflict alerts:', loadError);
        error.textContent = `${loadError.message} Run py database.py to apply the additive review schema.`;
        error.classList.remove('hidden');
        tbody.innerHTML = '<tr><td colspan="4">Conflict alerts are unavailable.</td></tr>';
      }
    }

  async function refreshConflictAlerts() {
      const button = $('#refresh-conflicts');
      const error = $('#conflict-review-error');
      button.disabled = true;
      error.classList.add('hidden');
      try {
        const response = await fetch('/api/conflicts/detect', { method: 'POST' });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || 'Conflict scan could not be completed.');
        renderConflictAlerts(result.alerts);
        showToast(`${result.new_alerts} new potential cross-institution alert(s) found. Alerts are not proof of misconduct.`);
      } catch (scanError) {
        console.error('Unable to check cross-institution enrolments:', scanError);
        error.textContent = scanError.message;
        error.classList.remove('hidden');
      } finally {
        button.disabled = false;
      }
    }

  async function saveConflictReview(alertId) {
      const decision = $(`[data-conflict-decision="${CSS.escape(alertId)}"]`);
      const note = $(`[data-conflict-note="${CSS.escape(alertId)}"]`);
      const error = $('#conflict-review-error');
      error.classList.add('hidden');
      try {
        const response = await fetch(`/api/conflicts/${encodeURIComponent(alertId)}/review`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ decision: decision.value, note: note.value })
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || 'Review decision could not be saved.');
        await loadConflictAlerts();
        showToast('Conflict review decision and note saved to the shared database.');
      } catch (reviewError) {
        console.error('Unable to save conflict review:', reviewError);
        error.textContent = reviewError.message;
        error.classList.remove('hidden');
      }
    }
  function filteredStudents() {
    const query = searchTerm.trim().toLocaleLowerCase();
    return students.filter((student) => {
      const matchesStatus = statusFilter === 'all' || student.status === statusFilter;
      const recordText = [student.studentRef, student.displayName, student.apaarId, student.institution, student.course, student.ageBand, student.studyLevel].join(' ').toLocaleLowerCase();
      return matchesStatus && (!query || recordText.includes(query));
    });
  }

  function renderStudents() {
    const results = filteredStudents().sort((left, right) => {
      const a = String(left[sortField] || '').toLocaleLowerCase();
      const b = String(right[sortField] || '').toLocaleLowerCase();
      return a.localeCompare(b) * (sortDirection === 'ascending' ? 1 : -1);
    });
    const pages = Math.max(1, Math.ceil(results.length / pageSize));
    currentPage = Math.min(currentPage, pages);
    const first = (currentPage - 1) * pageSize;
    const visible = results.slice(first, first + pageSize);
    $('#student-table-body').innerHTML = visible.map((student) => `
      <tr>
        <td>${escapeHtml(student.studentRef)}</td>
        <td><span class="masked-id">${escapeHtml(student.apaarId)}</span></td>
        <td><span class="institution-cell" title="${escapeHtml(student.institution)}">${escapeHtml(student.institution || '—')}</span></td>
        <td>${escapeHtml(student.course || '—')}</td>
        <td>${statusBadge(student.status)}</td>
        <td><div class="table-action-group"><button class="detail-link" data-view="${escapeHtml(student.studentRef)}">View details</button><button class="detail-link" data-edit="${escapeHtml(student.studentRef)}">Edit</button></div></td>
      </tr>`).join('');
    $('#records-count-label').textContent = `${results.length} ${results.length === 1 ? 'record' : 'records'} found`;
    $('#pagination-summary').textContent = results.length
      ? `Showing ${first + 1}–${Math.min(first + pageSize, results.length)} of ${results.length} records`
      : 'Showing 0 records';
    $('#page-number').textContent = `${currentPage} / ${pages}`;
    $('#prev-page').disabled = currentPage <= 1;
    $('#next-page').disabled = currentPage >= pages;
    $('#empty-state').classList.toggle('hidden', results.length > 0);
    $('#student-table-body').classList.toggle('hidden', results.length === 0);
    $('#records-nav-count').textContent = String(students.length).padStart(2, '0');
    $$('.sort-button').forEach((button) => button.setAttribute('aria-sort', button.dataset.sort === sortField ? sortDirection : 'none'));
    renderAudit();
  }

  function openDetails(studentRef) {
    const student = students.find((record) => record.studentRef === studentRef);
    if (!student) {
      showToast('That demo record could not be found. Refresh the page and try again.', 'error');
      return;
    }
    $('#details-title').textContent = student.studentRef;
    $('#details-content').innerHTML = `
      <div class="detail-grid">
        <div class="detail-field"><span>Fictional display name</span><strong>${escapeHtml(student.displayName || 'Missing — manual review required')}</strong></div>
        <div class="detail-field"><span>Age band (demo)</span><strong>${escapeHtml(student.ageBand)}</strong></div>
        <div class="detail-field"><span>Study level</span><strong>${escapeHtml(student.studyLevel)}</strong></div>
        <div class="detail-field"><span>Optional demo email</span><strong>${escapeHtml(student.demoEmail || 'Not provided')}</strong></div>
        <div class="detail-field"><span>Optional demo mobile</span><strong>${escapeHtml(student.demoMobile || 'Not provided')}</strong></div>
        <div class="detail-field"><span>Optional demo enrollment date</span><strong>${escapeHtml(student.demoDate || 'Not provided')}</strong></div>
        <div class="detail-field"><span>Student reference</span><strong>${escapeHtml(student.studentRef)}</strong></div>
        <div class="detail-field"><span>Masked demo APAAR ID</span><strong>${escapeHtml(student.apaarId)}</strong></div>
        <div class="detail-field"><span>Institution</span><strong>${escapeHtml(student.institution || 'Missing')}</strong></div>
        <div class="detail-field"><span>Course</span><strong>${escapeHtml(student.course || 'Missing')}</strong></div>
        <div class="detail-field"><span>Record status</span><strong>${statusBadge(student.status)}</strong></div>
      </div>
      <div class="detail-issues"><strong>Current validation issues</strong>${data.issuesFor(student).length
        ? `<ul>${data.issuesFor(student).map((issue) => `<li><b>${escapeHtml(issue.severity)}</b> · ${escapeHtml(issue.fieldLabel)}: ${escapeHtml(issue.reason)}</li>`).join('')}</ul>`
        : '<p>No basic format issues detected.</p>'}</div>
      <p class="detail-disclaimer">Fictional demo data only. This record has not been checked against an official source.</p>`;
    selectedStudentRef = student.studentRef;
    $('#details-backdrop').classList.remove('hidden');
    $('[data-close-modal]').focus();
  }

  function openEdit(studentRef) {
    const student = students.find((record) => record.studentRef === studentRef);
    if (!student) {
      showToast('That demo record could not be found. Refresh the page and try again.', 'error');
      return;
    }
    selectedStudentRef = student.studentRef;
    $('#edit-title').textContent = 'Edit student';
    $('#edit-original-ref').value = student.studentRef;
    $('#edit-ref').value = student.studentRef;
    $('#edit-apaar').value = student.apaarId;
    $('#edit-name').value = student.displayName;
    $('#edit-age-band').value = student.ageBand;
    $('#edit-study-level').value = student.studyLevel;
    $('#edit-demo-email').value = student.demoEmail || '';
    $('#edit-demo-mobile').value = student.demoMobile || '';
    $('#edit-demo-date').value = student.demoDate || '';
    $('#edit-institution').value = student.institution;
    $('#edit-course').value = student.course;
    $('#edit-status').value = student.status;
    $('#save-student').textContent = 'Save changes';
    $('#edit-error').classList.add('hidden');
    $('#edit-backdrop').classList.remove('hidden');
    $('#edit-ref').focus();
  }

  function saveEdit(event) {
    event.preventDefault();
    const error = $('#edit-error');
    error.classList.add('hidden');
    $$('[data-field-error]').forEach((message) => {
      message.textContent = '';
      message.classList.add('hidden');
      message.closest('.form-field').querySelector('input, select').removeAttribute('aria-invalid');
    });
    const originalRef = $('#edit-original-ref').value;
    const studentRef = $('#edit-ref').value.trim();
    const apaarId = $('#edit-apaar').value.trim();
    const displayName = $('#edit-name').value.trim();
    const ageBand = $('#edit-age-band').value;
    const studyLevel = $('#edit-study-level').value;
    const demoEmail = $('#edit-demo-email').value.trim();
    const demoMobile = $('#edit-demo-mobile').value.trim();
    const demoDate = $('#edit-demo-date').value;
    const institution = $('#edit-institution').value.trim();
    const course = $('#edit-course').value.trim();
    const status = $('#edit-status').value;
    const isAdding = !originalRef;
    const priorRecord = students.find((record) => record.studentRef === originalRef);
    if (!isAdding && !priorRecord) {
      error.textContent = 'This demo record changed or was removed in another view. Close this form and reload the record list.';
      error.classList.remove('hidden');
      return;
    }
    const fieldErrors = {};
    if (!/^SIH-DEMO-\d{3}$/.test(studentRef)) fieldErrors.studentRef = 'Use the unique format SIH-DEMO-###.';
    else if (students.some((record) => record.studentRef === studentRef && record.studentRef !== originalRef)) fieldErrors.studentRef = 'This demo reference is already in use.';
    if (!/^[•*]{4} [•*]{4} \d{4}$/.test(apaarId)) fieldErrors.apaarId = 'Use the fictional masked format •••• •••• ####. This does not create a genuine APAAR ID.';
    else if (students.some((record) => record.apaarId === apaarId && record.studentRef !== originalRef)) fieldErrors.apaarId = 'This demo placeholder is already used by another record.';
    if (!displayName || displayName.length > 60) fieldErrors.displayName = 'Enter a fictional display label (1–60 characters).';
    if (!['Under 18', '18–20', '21–23', '24+'].includes(ageBand)) fieldErrors.ageBand = 'Choose an age band from the list.';
    if (!['Secondary', 'Undergraduate', 'Postgraduate', 'Other'].includes(studyLevel)) fieldErrors.studyLevel = 'Choose a study level from the list.';
    if (demoEmail && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(demoEmail)) fieldErrors.demoEmail = 'Enter a valid fictional email format or leave this optional field blank.';
    if (demoMobile && !/^[6-9]\d{9}$/.test(demoMobile)) fieldErrors.demoMobile = 'Use a 10-digit fictional demo value beginning with 6–9, or leave blank.';
    if (demoDate && !isValidCalendarDate(demoDate)) fieldErrors.demoDate = 'Choose a real calendar date or leave this optional field blank.';
    if (!institution || institution.length > 120) fieldErrors.institution = 'Institution is required (maximum 120 characters).';
    if (!course || course.length > 100) fieldErrors.course = 'Course is required (maximum 100 characters).';
    if (!['valid', 'pending', 'error'].includes(status)) fieldErrors.status = 'Choose a permitted demo status.';
    if (Object.keys(fieldErrors).length) {
      Object.entries(fieldErrors).forEach(([field, message]) => {
        const fieldMessage = $(`[data-field-error="${field}"]`);
        fieldMessage.textContent = message;
        fieldMessage.classList.remove('hidden');
        fieldMessage.closest('.form-field').querySelector('input, select').setAttribute('aria-invalid', 'true');
      });
      $(`[data-field-error="${Object.keys(fieldErrors)[0]}"]`).closest('.form-field').querySelector('input, select').focus();
      return;
    }
    const values = { studentRef, apaarId, displayName, ageBand, studyLevel, demoEmail, demoMobile, demoDate, institution, course, status };
    const prior = priorRecord;
    const updated = { ...(prior || {}), ...values };
    if (data.issuesFor(updated).some((issue) => issue.category === 'error')) updated.status = 'error';
    const next = isAdding ? [...students, updated] : students.map((record) => record.studentRef === originalRef ? updated : record);
    const changedFields = isAdding ? Object.keys(values) : Object.keys(values).filter((key) => prior[key] !== values[key]);
    try {
      data.write(next);
      data.logChange(studentRef, isAdding ? 'Added' : 'Edited', changedFields);
      $('#edit-backdrop').classList.add('hidden');
      refreshRecords();
      showToast(isAdding ? 'Fictional demo student added successfully.' : 'Demo student record saved successfully.');
    } catch (saveError) {
      console.error('Unable to save the demo record:', saveError);
      if (JSON.stringify(students) !== JSON.stringify(next)) {
        error.textContent = saveError.message;
        error.classList.remove('hidden');
      } else {
        $('#edit-backdrop').classList.add('hidden');
        refreshRecords();
        showToast(`Record saved, but audit history could not be updated: ${saveError.message}`, 'error');
      }
    }
  }

  function renderAudit() {
    const list = $('#audit-list');
    if (!list) return;
    try {
      const entries = data.readAudit();
      list.innerHTML = entries.length ? entries.slice(0, 12).map((entry) => `
        <div class="audit-entry"><strong>${escapeHtml(entry.reference)}</strong><span>${escapeHtml(entry.action)}</span><small>${escapeHtml(entry.fields.join(', ') || '—')}${entry.reviewStatus ? ` · ${escapeHtml(entry.reviewStatus)}` : ''}</small><time datetime="${escapeHtml(entry.timestamp)}">${escapeHtml(new Intl.DateTimeFormat('en', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(entry.timestamp)))}</time>${entry.correctionId ? `<small class="audit-correction-detail">${entry.previousValue !== undefined ? `Previous: ${escapeHtml(entry.previousValue)} · Updated: ${escapeHtml(entry.updatedValue)}` : ''}${entry.reason ? `Reason: ${escapeHtml(entry.reason)}` : ''}</small>` : ''}</div>`).join('')
        : '<p class="audit-empty">No changes have been recorded in this browser yet.</p>';
    } catch (error) {
      console.error('Unable to render demo audit history:', error);
      list.innerHTML = `<p class="audit-empty audit-error">${escapeHtml(error.message)}</p>`;
    }
  }

  function deleteSelectedStudent() {
    const student = students.find((record) => record.studentRef === selectedStudentRef);
    if (!student) return;
    if (!window.confirm(`Delete fictional demo record ${student.studentRef}? This action cannot be undone.`)) return;
    const next = students.filter((record) => record.studentRef !== student.studentRef);
    try {
      data.write(next);
      data.logChange(student.studentRef, 'Deleted', []);
      $('#details-backdrop').classList.add('hidden');
      selectedStudentRef = null;
      refreshRecords();
      showToast('The selected fictional demo record was deleted.');
    } catch (error) {
      console.error('Unable to delete the demo record:', error);
      if (JSON.stringify(data.read()) === JSON.stringify(next)) {
        $('#details-backdrop').classList.add('hidden');
        refreshRecords();
        showToast(`Record deleted, but audit history could not be updated: ${error.message}`, 'error');
      } else showToast(error.message, 'error');
    }
  }

  function resetDemoData() {
    if (!window.confirm('Reset all demo student records to the original fictional sample dataset? This removes demo edits and additions.')) return;
    let hadRecords;
    try {
      hadRecords = students.length > 0;
      students = data.reset();
      searchTerm = '';
      statusFilter = 'all';
      currentPage = 1;
      $('#search-input').value = '';
      $('#status-filter').value = 'all';
      renderPage();
    } catch (error) {
      console.error('Unable to reset demo records:', error);
      refreshRecords();
      showToast(error.message, 'error');
      return;
    }
    try {
      data.logChange('ALL DEMO RECORDS', 'Reset', hadRecords ? ['dataset'] : []);
      showToast('Demo records were reset to the original fictional sample dataset.');
    } catch (error) {
      console.error('Demo records were reset, but the reset could not be recorded in audit history:', error);
      showToast(`Demo data was reset, but audit history could not be updated: ${error.message}`, 'error');
    }
  }

  function openAdd() {
    $('#edit-form').reset();
    selectedStudentRef = null;
    $('#edit-title').textContent = 'Add student';
    $('#edit-original-ref').value = '';
    $('#edit-ref').value = nextReference();
    $('#edit-apaar').value = placeholderFor($('#edit-ref').value);
    $('#edit-name').value = `Demo Learner ${$('#edit-ref').value.slice(-3)}`;
    $('#edit-age-band').value = '18–20';
    $('#edit-study-level').value = 'Undergraduate';
    $('#edit-status').value = 'pending';
    $$('[data-field-error]').forEach((message) => message.classList.add('hidden'));
    $('#save-student').textContent = 'Add student';
    $('#edit-error').classList.add('hidden');
    $('#edit-backdrop').classList.remove('hidden');
    $('#edit-ref').focus();
  }

  function nextReference() {
    const occupied = new Set(students.map((student) => student.studentRef));
    for (let number = 1; number <= 999; number += 1) {
      const reference = `SIH-DEMO-${String(number).padStart(3, '0')}`;
      if (!occupied.has(reference)) return reference;
    }
    return '';
  }

  function placeholderFor(reference) {
    const digits = Number(reference.slice(-3)) % 10000;
    return `•••• •••• ${String(digits).padStart(4, '0')}`;
  }

  function isValidCalendarDate(value) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
    const [year, month, day] = value.split('-').map(Number);
    const date = new Date(Date.UTC(year, month - 1, day));
    return date.getUTCFullYear() === year && date.getUTCMonth() === month - 1 && date.getUTCDate() === day;
  }

  function renderValidation() {
    const report = data.assessAll(students);
    $('#quality-total').textContent = report.counts.total;
    $('#quality-valid').textContent = report.counts.valid;
    $('#quality-errors').textContent = report.counts.errors;
    $('#quality-warnings').textContent = report.counts.warnings;
    $('#quality-manual').textContent = report.counts.manualReview;
    $('#quality-duplicates').textContent = report.counts.duplicateIdentifiers;
    $('#validation-updated').textContent = `Live findings from ${report.counts.total} latest shared demo records · ${new Intl.DateTimeFormat('en', { hour: 'numeric', minute: '2-digit' }).format(new Date())}`;

    const allRows = [...report.findings];
    report.records.filter((item) => item.quality === 'valid').forEach(({ record }) => {
      allRows.push({
        studentRef: record.studentRef,
        fieldLabel: 'Record',
        reason: 'No detected errors, warnings, or duplicate identifier matches.',
        severity: 'Valid',
        category: 'valid',
        action: 'No action required. This is a format-only demo result, not identity verification.',
        relatedRefs: [record.studentRef]
      });
    });
    const filtered = allRows.filter((finding) => {
      const matchesFilter = qualityFilter === 'all' || finding.category === qualityFilter;
      const searchText = [finding.studentRef, finding.relatedRefs.join(' '), finding.fieldLabel, finding.reason, finding.severity, finding.action].join(' ').toLocaleLowerCase();
      return matchesFilter && (!qualitySearch || searchText.includes(qualitySearch.trim().toLocaleLowerCase()));
    });
    const pageCount = Math.max(1, Math.ceil(filtered.length / qualityPageSize));
    qualityPage = Math.min(qualityPage, pageCount);
    const start = (qualityPage - 1) * qualityPageSize;
    const visible = filtered.slice(start, start + qualityPageSize);
    $('#validation-results').innerHTML = visible.map((finding) => `
      <tr>
        <td>${escapeHtml(finding.studentRef)}${finding.relatedRefs.length > 1 ? `<small class="related-records">Matches: ${finding.relatedRefs.map(escapeHtml).join(', ')}</small>` : ''}</td>
        <td>${escapeHtml(finding.fieldLabel)}</td>
        <td>${escapeHtml(finding.reason)}</td>
        <td><span class="severity-badge severity-${finding.category}">${escapeHtml(finding.severity)}</span></td>
        <td>${escapeHtml(finding.action)}</td>
        <td><a class="detail-link" href="students.html?student=${encodeURIComponent(finding.studentRef)}">Open record</a></td>
      </tr>`).join('');
    $('#validation-empty').classList.toggle('hidden', visible.length > 0);
    $('#validation-results').closest('table').classList.toggle('hidden', visible.length === 0);
    $('#quality-result-summary').textContent = filtered.length
      ? `Showing ${start + 1}–${Math.min(start + qualityPageSize, filtered.length)} of ${filtered.length} rows`
      : 'No matching findings';
    $('#quality-page-number').textContent = `${qualityPage} / ${pageCount}`;
    $('#quality-prev').disabled = qualityPage <= 1;
    $('#quality-next').disabled = qualityPage >= pageCount;
    $('#duplicate-results').innerHTML = report.duplicates.map((duplicate) => `
      <tr><td>${escapeHtml(duplicate.field === 'apaarId' ? 'Masked demo identifier' : 'Student reference')}</td>
      <td>${duplicate.refs.map((reference) => `<a class="detail-link duplicate-ref" href="students.html?student=${encodeURIComponent(reference)}">${escapeHtml(reference)}</a>`).join(' ')}</td>
      <td><span class="severity-badge severity-manual-review">Manual review</span></td></tr>`).join('');
    $('#duplicate-results').classList.toggle('hidden', report.duplicates.length === 0);
    $('#duplicate-empty').classList.toggle('hidden', report.duplicates.length > 0);
  }

  function csvEscape(value) {
    return `"${String(value ?? '').replace(/"/g, '""')}"`;
  }

  function downloadCsv(filename, rows) {
    try {
      const csv = rows.map((row) => row.map(csvEscape).join(',')).join('\r\n');
      const blob = new Blob([`\uFEFF${csv}`], { type: 'text/csv;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = filename;
      document.body.append(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      showToast(`${filename} downloaded with fictional demo data only.`);
    } catch (error) {
      console.error(`Unable to export ${filename}:`, error);
      showToast(`Could not generate the CSV report: ${error.message}`, 'error');
    }
  }

  function exportValidationFindings() {
    const report = data.assessAll(students);
    const rows = [['Student reference', 'Field', 'Severity', 'Issue description', 'Recommended action']];
    report.findings.forEach((finding) => rows.push([
      finding.studentRef, finding.fieldLabel, finding.severity, finding.reason, finding.action
    ]));
    downloadCsv('sih-demo-validation-findings.csv', rows);
  }

  function exportDuplicateSummary() {
    const report = data.assessAll(students);
    const rows = [['Identifier field', 'Matching record references', 'Match count', 'Review status']];
    report.duplicates.forEach((duplicate) => rows.push([
      duplicate.field === 'apaarId' ? 'Masked demo identifier' : 'Student reference',
      duplicate.refs.join('; '), duplicate.refs.length, 'Manual review required'
    ]));
    downloadCsv('sih-demo-duplicate-summary.csv', rows);
  }

  async function loadCsvUploadOptions() {
    const submitButton = $('#submit-csv-upload');
    const error = $('#csv-upload-error');
    try {
      const [configResponse, institutionsResponse] = await Promise.all([
        fetch('/api/upload-config'),
        fetch('/api/institutions')
      ]);
      const config = await configResponse.json();
      const institutions = await institutionsResponse.json();
      if (!configResponse.ok) throw new Error(config.error || 'Could not load the CSV format settings.');
      if (!institutionsResponse.ok) throw new Error(institutions.error || 'Could not load colleges from the shared database.');

      $('#csv-required-columns').textContent = config.required_columns.join(', ');
      $('#csv-id-pattern').textContent = config.simulated_id_pattern;
      const uniqueInstitutions = new Map();
      institutions.forEach((institution) => {
        uniqueInstitutions.set(institution.institution_id, institution.institution_name);
      });
      const select = $('#upload-institution');
      select.replaceChildren(new Option('Select a college', ''));
      uniqueInstitutions.forEach((name, id) => {
        select.add(new Option(name, id));
      });
      if (!uniqueInstitutions.size) throw new Error('No colleges are configured in the shared database.');
      submitButton.disabled = false;
      error.classList.add('hidden');
    } catch (loadError) {
      console.error('Unable to load CSV upload settings:', loadError);
      error.textContent = `${loadError.message} Start the Flask app and initialize the existing database with py database.py.`;
      error.classList.remove('hidden');
    }
  }

  function renderCsvUploadReport(report) {
    latestUploadReport = report;
    const summary = report.summary;
    $('#csv-upload-batch').textContent = `${report.filename} · Batch ${report.batch_id}${report.already_processed ? ' · This exact file was already processed; saved results are shown.' : ' · Results saved to the shared local database.'}`;
    $('#csv-total-rows').textContent = summary.total_rows;
    $('#csv-valid-rows').textContent = summary.valid_rows;
    $('#csv-error-rows').textContent = summary.rows_with_errors;
    $('#csv-warning-rows').textContent = summary.rows_with_warnings;
    $('#csv-repeated-ids').textContent = summary.repeated_ids;
    const rowSeverities = new Map();
    report.results.forEach((result) => {
      if (!rowSeverities.has(result.row_number)) rowSeverities.set(result.row_number, new Set());
      rowSeverities.get(result.row_number).add(result.severity);
    });
    const warningOnlyRows = [...rowSeverities.values()].filter((severities) =>
      severities.has('WARNING') && !severities.has('ERROR')
    ).length;
    $('#csv-warning-rows').textContent = warningOnlyRows;
    $('#csv-import-status').textContent = `Pre-import review: ${summary.valid_rows} valid row(s), ${warningOnlyRows} warning-only row(s) eligible with warnings preserved, and ${summary.rows_with_errors} row(s) rejected for blocking errors.`;
    $('#import-upload-batch').disabled = false;
    $('#import-upload-batch').textContent = 'Import eligible rows';
    $('#csv-import-error').classList.add('hidden');
    $('#csv-dashboard-link').classList.add('hidden');
    $('#csv-upload-results').innerHTML = report.results.map((result) => `
      <tr>
        <td>${escapeHtml(result.row_number)}</td>
        <td>${escapeHtml(result.field || '—')}</td>
        <td>${escapeHtml(result.issue)}</td>
        <td><span class="severity-badge severity-${result.severity === 'ERROR' ? 'error' : result.severity === 'WARNING' ? 'warning' : 'valid'}">${escapeHtml(result.severity)}</span></td>
        <td>${escapeHtml(result.explanation)}</td>
        <td>${escapeHtml(result.suggested_correction || '—')}</td>
      </tr>`).join('');
    $('#csv-upload-report').classList.remove('hidden');
  }

  async function submitCsvUpload(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const submitButton = $('#submit-csv-upload');
    const error = $('#csv-upload-error');
    error.classList.add('hidden');
    latestUploadReport = null;
    submitButton.disabled = true;
    submitButton.textContent = 'Validating CSV…';
    try {
      const response = await fetch('/api/uploads', {
        method: 'POST',
        body: new FormData(form)
      });
      const result = await response.json();
      if (!response.ok) {
        const missing = result.missing_columns?.length
          ? ` Missing columns: ${result.missing_columns.join(', ')}.`
          : '';
        throw new Error(`${result.error || 'CSV upload failed.'}${missing}`);
      }
      renderCsvUploadReport(result);
      $('#csv-upload-report').scrollIntoView({ behavior: 'smooth', block: 'start' });
    } catch (uploadError) {
      console.error('CSV upload could not be completed:', uploadError);
      error.textContent = uploadError.message;
      error.classList.remove('hidden');
    } finally {
      submitButton.disabled = false;
      submitButton.textContent = 'Validate and save CSV';
    }
  }

  function exportCsvUploadReport() {
    if (!latestUploadReport) {
      showToast('Upload and validate a CSV before downloading its report.', 'error');
      return;
    }
    const rows = [[
      'CSV row number', 'Field', 'Issue', 'Severity', 'Explanation', 'Suggested correction'
    ]];
    latestUploadReport.results.forEach((result) => rows.push([
      result.row_number, result.field, result.issue, result.severity,
      result.explanation, result.suggested_correction
    ]));
    downloadCsv('apaar-connect-csv-validation-report.csv', rows);
  }

  async function importCsvUploadBatch() {
    if (!latestUploadReport?.batch_id) {
      showToast('Validate and save a CSV batch before importing.', 'error');
      return;
    }
    const report = latestUploadReport;
    const error = $('#csv-import-error');
    const button = $('#import-upload-batch');
    const rowSeverities = new Map();
    report.results.forEach((result) => {
      if (!rowSeverities.has(result.row_number)) rowSeverities.set(result.row_number, new Set());
      rowSeverities.get(result.row_number).add(result.severity);
    });
    const warningOnly = [...rowSeverities.values()].filter((severities) =>
      severities.has('WARNING') && !severities.has('ERROR')
    ).length;
    const rejected = report.summary.rows_with_errors;
    const valid = report.summary.valid_rows;
    if (!window.confirm(
      `Import batch ${report.batch_id}?\n\n` +
      `${valid} valid row(s)\n${warningOnly} warning-only row(s) (will remain flagged)\n` +
      `${rejected} rejected row(s) (blocking errors; will not be imported)\n\n` +
      'Existing enrolments will not be overwritten. Continue?'
    )) return;

    error.classList.add('hidden');
    button.disabled = true;
    button.textContent = 'Importing…';
    try {
      const response = await fetch(`/api/uploads/${encodeURIComponent(report.batch_id)}/import`, {
        method: 'POST'
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || 'The batch could not be imported.');
      $('#csv-import-status').textContent = result.already_imported
        ? `This batch was already imported. ${result.imported_rows} record(s) were imported previously; ${result.warning_only_rows} warning-only row(s) remain flagged and ${result.rejected_rows} row(s) were rejected. No duplicates were created.`
        : `Import complete: ${result.imported_rows} row(s) imported, including ${result.warning_only_rows} warning-only row(s); ${result.rejected_rows} blocking-error row(s) rejected. ${result.new_cross_institution_alerts} new potential cross-institution alert(s) found. No existing enrolments were overwritten.`;
      button.textContent = result.already_imported ? 'Already imported' : 'Import complete';
      $('#csv-dashboard-link').classList.remove('hidden');
      showToast(result.already_imported ? 'This batch was already imported; no duplicates were created.' : 'Eligible CSV rows were imported into shared enrolments.');
    } catch (importError) {
      console.error('CSV batch import failed:', importError);
      error.textContent = importError.message;
      error.classList.remove('hidden');
      button.disabled = false;
      button.textContent = 'Import eligible rows';
    }
  }

  function renderCorrections() {
    const suggestions = data.correctionSuggestions(students);
    const statuses = data.correctionStatuses();
    const items = suggestions.map((suggestion) => ({
      ...suggestion, reviewStatus: statuses.get(suggestion.correctionId) || suggestion.status
    }));
    const approved = new Set([...statuses.entries()].filter(([, status]) => status === 'approved').map(([id]) => id)).size;
    const rejected = new Set([...statuses.entries()].filter(([, status]) => status === 'rejected').map(([id]) => id)).size;
    $('#correction-pending-count').textContent = items.filter((item) => item.reviewStatus === 'pending').length;
    $('#correction-approved-count').textContent = approved;
    $('#correction-rejected-count').textContent = rejected;
    $('#correction-manual-count').textContent = items.filter((item) => item.reviewStatus === 'manual-review').length;
    $('#suggestion-count').textContent = `${items.length} current suggestion${items.length === 1 ? '' : 's'} generated from the shared demo records.`;

    const query = correctionSearch.trim().toLocaleLowerCase();
    const filtered = items.filter((item) => {
      const matchesStatus = correctionFilter === 'all' || item.reviewStatus === correctionFilter;
      const searchText = [item.studentRef, item.fieldLabel, item.original, item.proposed, item.reason, item.risk, item.validationRule].join(' ').toLocaleLowerCase();
      return matchesStatus && (!query || searchText.includes(query));
    }).sort((left, right) => {
      const a = String(left[correctionSort] || '').toLocaleLowerCase();
      const b = String(right[correctionSort] || '').toLocaleLowerCase();
      return a.localeCompare(b) * (correctionDirection === 'ascending' ? 1 : -1);
    });
    $('#suggestion-list').innerHTML = filtered.map((item) => {
      const safeToApply = item.kind === 'formatting' || item.kind === 'email-normalization';
      const statusLabel = item.reviewStatus === 'manual-review' ? 'Manual review'
        : item.reviewStatus === 'approved' ? 'Approved'
          : item.reviewStatus === 'rejected' ? 'Rejected' : 'Pending';
      const safeActions = ['pending', 'manual-review'].includes(item.reviewStatus) && safeToApply
        ? `<button class="button button-primary" data-correction-action="approved" data-correction-id="${escapeHtml(item.correctionId)}">Apply Suggestion</button>
           <button class="button button-secondary" data-correction-action="rejected" data-correction-id="${escapeHtml(item.correctionId)}">Reject Suggestion</button>
           ${item.reviewStatus === 'pending' ? `<button class="button button-secondary" data-correction-action="manual-review" data-correction-id="${escapeHtml(item.correctionId)}">Request Manual Review</button>` : ''}`
        : item.reviewStatus === 'pending'
          ? `<button class="button button-secondary" data-correction-action="manual-review" data-correction-id="${escapeHtml(item.correctionId)}">Request Manual Review</button>`
          : '';
      return `<article class="suggestion-card">
        <div class="suggestion-header"><div><span class="eyebrow">${escapeHtml(item.studentRef)}</span><h3>${escapeHtml(item.fieldLabel)}</h3></div>
          <div class="suggestion-badges"><span class="severity-badge severity-${item.risk.toLowerCase()}">${escapeHtml(item.risk)} risk</span><span class="severity-badge correction-status correction-status-${escapeHtml(item.reviewStatus)}">${escapeHtml(statusLabel)}</span></div>
        </div>
        <div class="suggestion-values"><div><span>Current value</span><code>${escapeHtml(item.original || 'Blank')}</code></div><span class="suggestion-arrow" aria-hidden="true">→</span><div><span>Proposed value</span><code>${escapeHtml(item.proposed)}</code></div></div>
        <p class="suggestion-reason"><strong>Reason:</strong> ${escapeHtml(item.reason)}</p>
        <p class="suggestion-reason"><strong>Validation rule:</strong> ${escapeHtml(item.validationRule)} · <strong>Risk:</strong> ${escapeHtml(item.risk)} · Formatting does not establish record authenticity.</p>
        <div class="suggestion-actions">${safeActions}<a class="button button-secondary" href="students.html?student=${encodeURIComponent(item.studentRef)}">View Student Record</a></div>
      </article>`;
    }).join('');
    $('#suggestions-empty').classList.toggle('hidden', filtered.length > 0);
    $('#suggestion-list').classList.toggle('hidden', filtered.length === 0);
    $('#suggestions-empty strong').textContent = items.length ? 'No suggestions match these filters' : 'No current suggestions';
    $('#suggestions-empty p').textContent = items.length
      ? 'Try another status, search term, or sort option.'
      : 'The queue is generated from current demo records. Edit or validate records to refresh it.';
  }

  function reviewCorrection(correctionId, decision) {
    let currentRecords;
    let suggestion;
    try {
      currentRecords = data.read();
      suggestion = data.correctionSuggestions(currentRecords).find((item) => item.correctionId === correctionId);
    } catch (error) {
      showToast(error.message, 'error');
      return;
    }
    const priorStatus = data.correctionStatuses().get(correctionId);
    if (!suggestion || ['approved', 'rejected'].includes(priorStatus) ||
      (priorStatus === 'manual-review' && decision === 'manual-review')) {
      showToast('This suggestion is no longer pending. Refresh the queue and try again.', 'error');
      return;
    }
    if (!['approved', 'rejected', 'manual-review'].includes(decision) ||
      (decision === 'approved' && !['formatting', 'email-normalization'].includes(suggestion.kind))) {
      showToast('Only a pending, explicitly selected safe formatting suggestion can be applied.', 'error');
      return;
    }

    if (decision === 'approved') {
      const confirmed = window.confirm(`Apply this selected rule-based suggestion to ${suggestion.studentRef}?\n\nField: ${suggestion.fieldLabel}\nCurrent: "${suggestion.original}"\nProposed: "${suggestion.proposed}"\nReason: ${suggestion.reason}\nValidation rule: ${suggestion.validationRule}\nRisk: ${suggestion.risk}\n\nFormatting does not establish record authenticity.`);
      if (!confirmed) return;
      const record = currentRecords.find((candidate) => candidate.studentRef === suggestion.studentRef);
      if (!record || record[suggestion.field] !== suggestion.original) {
        showToast('The record changed since this suggestion was generated. Review the refreshed queue.', 'error');
        refreshRecords();
        return;
      }
      const updatedRecord = { ...record, [suggestion.field]: suggestion.proposed };
      const next = currentRecords.map((candidate) => candidate.studentRef === suggestion.studentRef ? updatedRecord : candidate);
      const assessed = data.assessAll(next).records.find((item) => item.record.studentRef === suggestion.studentRef);
      updatedRecord.status = assessed.quality === 'error' ? 'error'
        : assessed.quality === 'manual-review' || record.status === 'pending' ? 'pending' : 'valid';
      try {
        data.write(next);
      } catch (error) {
        console.error('Unable to apply the selected demo correction:', error);
        showToast(error.message, 'error');
        return;
      }
      try {
        data.logCorrection({
          correctionId, reference: suggestion.studentRef, field: suggestion.field,
          action: 'Correction approved', reviewStatus: 'approved', reason: suggestion.reason,
          previousValue: suggestion.original, updatedValue: suggestion.proposed
        });
      } catch (error) {
        console.error('The correction was saved, but its audit entry could not be saved:', error);
        refreshRecords();
        showToast(`Correction applied, but audit history could not be saved: ${error.message}`, 'error');
        return;
      }
      refreshRecords();
      showToast('Approved suggestion applied and the affected record was revalidated.');
      return;
    }

    const reviewStatus = decision;
    const action = decision === 'rejected' ? 'Correction rejected' : 'Manual review requested';
    try {
      data.logCorrection({
        correctionId, reference: suggestion.studentRef, field: suggestion.field,
        action, reviewStatus, reason: decision === 'rejected'
          ? 'Reviewer rejected the proposed correction; the student record was not changed.'
          : 'Reviewer requested a human check; no student data was changed.'
      });
      refreshRecords();
      showToast(decision === 'rejected'
        ? 'Suggestion rejected; the student record was not changed.'
        : 'Manual review requested; the student record was not changed.');
    } catch (error) {
      console.error('Unable to record the correction review decision:', error);
      showToast(error.message, 'error');
    }
  }

  function renderPage() {
    if (page === 'dashboard') renderDashboard();
    if (page === 'students') renderStudents();
    if (page === 'validation') renderValidation();
    if (page === 'corrections') renderCorrections();
  }

  function setupSharedControls() {
    const menu = $('#menu-toggle');
    if (menu) menu.addEventListener('click', () => {
      const open = $('#sidebar').classList.toggle('open');
      $('#sidebar-backdrop').classList.toggle('open', open);
      menu.setAttribute('aria-expanded', String(open));
    });
    const backdrop = $('#sidebar-backdrop');
    const closeSidebar = () => {
      $('#sidebar')?.classList.remove('open');
      backdrop?.classList.remove('open');
      menu?.setAttribute('aria-expanded', 'false');
    };
    backdrop?.addEventListener('click', closeSidebar);
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') {
        closeSidebar();
        $('#details-backdrop')?.classList.add('hidden');
        $('#edit-backdrop')?.classList.add('hidden');
      }
    });
    $$('[data-close-modal]').forEach((button) => button.addEventListener('click', () => $('#details-backdrop').classList.add('hidden')));
    $$('[data-close-edit]').forEach((button) => button.addEventListener('click', () => $('#edit-backdrop').classList.add('hidden')));
    $('#details-backdrop')?.addEventListener('click', (event) => {
      if (event.target === $('#details-backdrop')) $('#details-backdrop').classList.add('hidden');
    });
    $('#edit-backdrop')?.addEventListener('click', (event) => {
      if (event.target === $('#edit-backdrop')) $('#edit-backdrop').classList.add('hidden');
    });
  }

  function setupStudentsPage() {
    $('#search-input').addEventListener('input', (event) => {
      searchTerm = event.target.value;
      currentPage = 1;
      renderStudents();
    });
    $('#status-filter').addEventListener('change', (event) => {
      statusFilter = event.target.value;
      currentPage = 1;
      renderStudents();
    });
    $('#page-size').addEventListener('change', (event) => {
      pageSize = Number(event.target.value);
      currentPage = 1;
      renderStudents();
    });
    $('#prev-page').addEventListener('click', () => {
      currentPage = Math.max(1, currentPage - 1);
      renderStudents();
    });
    $('#next-page').addEventListener('click', () => {
      currentPage += 1;
      renderStudents();
    });
    $('#clear-filters').addEventListener('click', () => {
      searchTerm = '';
      statusFilter = 'all';
      currentPage = 1;
      $('#search-input').value = '';
      $('#status-filter').value = 'all';
      renderStudents();
    });
    $$('.sort-button').forEach((button) => button.addEventListener('click', () => {
      if (sortField === button.dataset.sort) {
        sortDirection = sortDirection === 'ascending' ? 'descending' : 'ascending';
      } else {
        sortField = button.dataset.sort;
        sortDirection = 'ascending';
      }
      currentPage = 1;
      renderStudents();
    }));
    $('#student-table-body').addEventListener('click', (event) => {
      const button = event.target.closest('button');
      if (!button) return;
      if (button.dataset.view) openDetails(button.dataset.view);
      if (button.dataset.edit) openEdit(button.dataset.edit);
    });
    $('#edit-form').addEventListener('submit', saveEdit);
    $('#add-student').addEventListener('click', openAdd);
    $('#delete-student').addEventListener('click', deleteSelectedStudent);
    $('#details-edit').addEventListener('click', () => {
      const reference = selectedStudentRef;
      $('#details-backdrop').classList.add('hidden');
      if (reference) openEdit(reference);
    });
    $('#reset-demo-data').addEventListener('click', resetDemoData);
    const queryRef = new URLSearchParams(window.location.search).get('student');
    if (queryRef) {
      const matched = students.find((student) => student.studentRef === queryRef);
      if (matched) {
        $('#search-input').value = queryRef;
        searchTerm = queryRef;
        renderStudents();
        openDetails(queryRef);
      }
    }
  }

  function setupValidationPage() {
    $('#csv-upload-form').addEventListener('submit', submitCsvUpload);
    $('#download-upload-report').addEventListener('click', exportCsvUploadReport);
    $('#import-upload-batch').addEventListener('click', importCsvUploadBatch);
    loadCsvUploadOptions();
    $('#validate-all').addEventListener('click', (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      $('#validation-loading').classList.remove('hidden');
      $('#validation-progress-label').textContent = 'Validation in progress';
      $('#validation-progress-bar').style.width = '0%';
      const recordSnapshot = [...students];
      let checked = 0;
      const advance = () => {
        if (checked >= recordSnapshot.length) {
          try {
            const result = data.validateAll(data.read());
            students = result.records;
            renderPage();
            $('#validation-progress-label').textContent = 'Validation complete';
            $('#validation-progress-count').textContent = `${students.length} records checked · ${result.report.findings.length} findings`;
            $('#validation-progress-bar').style.width = '100%';
            showToast(`Validation completed for ${students.length} fictional demo records.`);
          } catch (error) {
            console.error('Unable to validate all demo records:', error);
            showToast(error.message, 'error');
            $('#validation-progress-label').textContent = 'Validation could not be completed';
            $('#validation-progress-count').textContent = error.message;
          } finally {
            $('#validation-loading').classList.add('hidden');
            button.disabled = false;
            button.textContent = 'Validate All Records';
          }
          return;
        }
        checked += 1;
        const percentage = Math.round(checked / Math.max(recordSnapshot.length, 1) * 100);
        $('#validation-progress-bar').style.width = `${percentage}%`;
        $('#validation-progress-count').textContent = `${checked} of ${recordSnapshot.length} records checked`;
        window.setTimeout(advance, 70);
      };
      $('#validation-progress-count').textContent = `0 of ${recordSnapshot.length} records checked`;
      if (!recordSnapshot.length) {
        window.setTimeout(advance, 0);
      } else {
        window.setTimeout(advance, 70);
      }
    });
    $('#quality-search').addEventListener('input', (event) => {
      qualitySearch = event.target.value;
      qualityPage = 1;
      renderValidation();
    });
    $('#quality-filter').addEventListener('change', (event) => {
      qualityFilter = event.target.value;
      qualityPage = 1;
      renderValidation();
    });
    $('#clear-quality-filters').addEventListener('click', () => {
      qualitySearch = '';
      qualityFilter = 'all';
      qualityPage = 1;
      $('#quality-search').value = '';
      $('#quality-filter').value = 'all';
      renderValidation();
    });
    $('#quality-prev').addEventListener('click', () => {
      qualityPage = Math.max(1, qualityPage - 1);
      renderValidation();
    });
    $('#quality-next').addEventListener('click', () => {
      qualityPage += 1;
      renderValidation();
    });
    $('#export-findings').addEventListener('click', exportValidationFindings);
    $('#export-duplicates').addEventListener('click', exportDuplicateSummary);
  }

  function setupCorrectionsPage() {
    $('#refresh-conflicts').addEventListener('click', refreshConflictAlerts);
    $('#conflict-review-rows').addEventListener('click', (event) => {
      const button = event.target.closest('[data-save-conflict]');
      if (button) saveConflictReview(button.dataset.saveConflict);
    });
    loadConflictAlerts();
    $('#correction-search').addEventListener('input', (event) => {
      correctionSearch = event.target.value;
      renderCorrections();
    });
    $('#correction-filter').addEventListener('change', (event) => {
      correctionFilter = event.target.value;
      renderCorrections();
    });
    $('#correction-sort').addEventListener('change', (event) => {
      correctionSort = event.target.value;
      renderCorrections();
    });
    $('#correction-sort-direction').addEventListener('click', (event) => {
      correctionDirection = correctionDirection === 'ascending' ? 'descending' : 'ascending';
      event.currentTarget.textContent = correctionDirection === 'ascending' ? 'A–Z' : 'Z–A';
      event.currentTarget.setAttribute('aria-label', correctionDirection === 'ascending' ? 'Sort ascending' : 'Sort descending');
      renderCorrections();
    });
    $('#suggestion-list').addEventListener('click', (event) => {
      const button = event.target.closest('[data-correction-action]');
      if (button) reviewCorrection(button.dataset.correctionId, button.dataset.correctionAction);
    });
  }

  try {
    refreshRecords();
    setupSharedControls();
    if (page === 'students') setupStudentsPage();
    if (page === 'validation') setupValidationPage();
    if (page === 'dashboard') {
      $('#admission-config-form').addEventListener('submit', saveAdmissionSettings);
      loadDashboardSummary();
      ['#admission-institution', '#admission-programme', '#admission-year'].forEach((selector) => {
        $(selector).addEventListener('change', loadAdmissionMonitoring);
      });
    }
    if (page === 'corrections') setupCorrectionsPage();
    window.addEventListener('sih-demo-records-updated', refreshRecords);
    window.addEventListener('sih-demo-audit-updated', renderAudit);
    window.addEventListener('storage', (event) => {
      if (event.key === 'sih-demo-students-v2' || event.key === 'sih-demo-audit-v1') refreshRecords();
    });
  } catch (error) {
    console.error('Unable to initialize the student data page:', error);
    showAppError('The page could not be initialized. Reload it and try again.');
  }
})();
