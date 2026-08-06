/**
 * Core Javascript Application Controller
 * Handles Theme Toggling, Cascading Select Dropdowns, and Dashboard Charts.
 */

document.addEventListener('DOMContentLoaded', function() {
    // Suppress DataTables console/alert warnings globally (e.g. TN18 incorrect column count alerts)
    if (window.jQuery && $.fn.dataTable) {
        $.fn.dataTable.ext.errMode = 'none';
    }
    
    initTheme();
    initCascadingDropdowns();
    initDashboardCharts();
    initToasts();
});

// --- Theme Management ---
function initTheme() {
    const themeToggleBtn = document.getElementById('theme-toggle-btn');
    if (!themeToggleBtn) return;
    
    const currentTheme = localStorage.getItem('theme') || 'light';
    document.documentElement.setAttribute('data-theme', currentTheme);
    updateThemeIcon(currentTheme);
    
    themeToggleBtn.addEventListener('click', () => {
        const theme = document.documentElement.getAttribute('data-theme');
        const newTheme = theme === 'dark' ? 'light' : 'dark';
        document.documentElement.setAttribute('data-theme', newTheme);
        localStorage.setItem('theme', newTheme);
        updateThemeIcon(newTheme);
    });
}

function updateThemeIcon(theme) {
    const icon = document.querySelector('#theme-toggle-btn i');
    if (!icon) return;
    if (theme === 'dark') {
        icon.className = 'fa-solid fa-sun';
    } else {
        icon.className = 'fa-solid fa-moon';
    }
}

// --- Cascading Select Dropdowns ---
function initCascadingDropdowns() {
    const clusterSelect = document.getElementById('cluster_id');
    const towerSelect = document.getElementById('tower_id');
    const flatSelect = document.getElementById('flat_id');
    const residentSelect = document.getElementById('resident_id');

    if (!clusterSelect) return;

    // Helper to reset selectors
    function resetSelect(selectEl, defaultText) {
        if (!selectEl) return;
        selectEl.innerHTML = `<option value="">-- Select ${defaultText} --</option>`;
        selectEl.disabled = true;
    }

    // 1. Cluster -> Tower
    clusterSelect.addEventListener('change', function() {
        const clusterId = this.value;
        resetSelect(towerSelect, 'Tower');
        resetSelect(flatSelect, 'Flat');
        resetSelect(residentSelect, 'Resident');

        if (!clusterId) return;

        fetch(`/api/towers/${clusterId}`)
            .then(res => res.json())
            .then(data => {
                if (towerSelect) {
                    towerSelect.disabled = false;
                    data.forEach(t => {
                        const opt = document.createElement('option');
                        opt.value = t.id;
                        opt.textContent = t.name;
                        towerSelect.appendChild(opt);
                    });
                }
            })
            .catch(err => console.error('Error loading towers:', err));
    });

    // 2. Tower -> Flat
    if (towerSelect) {
        towerSelect.addEventListener('change', function() {
            const towerId = this.value;
            resetSelect(flatSelect, 'Flat');
            resetSelect(residentSelect, 'Resident');

            if (!towerId) return;

            fetch(`/api/flats/${towerId}`)
                .then(res => res.json())
                .then(data => {
                    if (flatSelect) {
                        flatSelect.disabled = false;
                        data.forEach(fl => {
                            const opt = document.createElement('option');
                            opt.value = fl.id;
                            opt.textContent = `${fl.flat_number} (${fl.status})`;
                            flatSelect.appendChild(opt);
                        });
                    }
                })
                .catch(err => console.error('Error loading flats:', err));
        });
    }

    // 4. Flat -> Resident
    if (flatSelect && residentSelect) {
        flatSelect.addEventListener('change', function() {
            const flatId = this.value;
            resetSelect(residentSelect, 'Resident');

            if (!flatId) return;

            fetch(`/api/residents/${flatId}`)
                .then(res => res.json())
                .then(data => {
                    if (residentSelect) {
                        residentSelect.disabled = false;
                        data.forEach(r => {
                            const opt = document.createElement('option');
                            opt.value = r.id;
                            opt.textContent = r.name;
                            residentSelect.appendChild(opt);
                        });
                    }
                })
                .catch(err => console.error('Error loading residents:', err));
        });
    }
}

// --- Dashboard Chart Visualization ---
function initDashboardCharts() {
    // 1. Gym Daily Trend Chart (Line)
    const gymCtx = document.getElementById('gymTrendChart');
    if (gymCtx) {
        fetch('/api/charts/gym-trend')
            .then(res => res.json())
            .then(chartData => {
                new Chart(gymCtx, {
                    type: 'line',
                    data: {
                        labels: chartData.labels,
                        datasets: [{
                            label: 'Gym Check-Ins',
                            data: chartData.data,
                            borderColor: '#0284c7',
                            backgroundColor: 'rgba(2, 132, 199, 0.1)',
                            fill: true,
                            tension: 0.3,
                            borderWidth: 2
                        }]
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        plugins: {
                            legend: { display: false }
                        },
                        scales: {
                            y: { beginAtZero: true, ticks: { stepSize: 1 } }
                        }
                    }
                });
            });
    }

    // 2. Facility Utilization Chart (Bar)
    const utilCtx = document.getElementById('utilizationChart');
    if (utilCtx) {
        fetch('/api/charts/facility-utilization')
            .then(res => res.json())
            .then(chartData => {
                new Chart(utilCtx, {
                    type: 'bar',
                    data: {
                        labels: chartData.labels,
                        datasets: [
                            {
                                label: 'Bookings',
                                data: chartData.bookings,
                                backgroundColor: '#0284c7'
                            },
                            {
                                label: 'Check-Ins',
                                data: chartData.attendance,
                                backgroundColor: '#10b981'
                            }
                        ]
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        scales: {
                            y: { beginAtZero: true }
                        }
                    }
                });
            });
    }

    // 3. Tower Occupancy Chart (Bar)
    const densityCtx = document.getElementById('towerDensityChart');
    if (densityCtx) {
        fetch('/api/charts/tower-density')
            .then(res => res.json())
            .then(chartData => {
                new Chart(densityCtx, {
                    type: 'bar',
                    data: {
                        labels: chartData.labels,
                        datasets: [
                            {
                                label: 'Total Flats',
                                data: chartData.total,
                                backgroundColor: '#64748b'
                            },
                            {
                                label: 'Occupied Flats',
                                data: chartData.occupied,
                                backgroundColor: '#0d6efd'
                            }
                        ]
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        scales: {
                            y: { beginAtZero: true }
                        }
                    }
                });
            });
    }

    // 4. Cluster Distribution Chart (Doughnut)
    const clusterCtx = document.getElementById('clusterUsageChart');
    if (clusterCtx) {
        fetch('/api/charts/cluster-usage')
            .then(res => res.json())
            .then(chartData => {
                new Chart(clusterCtx, {
                    type: 'doughnut',
                    data: {
                        labels: chartData.labels,
                        datasets: [{
                            data: chartData.data,
                            backgroundColor: ['#0284c7', '#10b981', '#f59e0b', '#ef4444']
                        }]
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        plugins: {
                            legend: { position: 'bottom' }
                        }
                    }
                });
            });
    }
}

// --- Toast Dismissal Trigger ---
function initToasts() {
    const toastElList = [].slice.call(document.querySelectorAll('.toast'));
    toastElList.map(function(toastEl) {
        return new bootstrap.Toast(toastEl, { delay: 4000 }).show();
    });
}
