<?php
// Installa e107 con gli stessi passi della sua procedura guidata; py-LAMP toglie
// questo file subito dopo. La via automatica di install.php (create_tables) nella
// 2.3 non arriva in fondo: qui serve solo a caricare le classi, poi si prosegue noi.
register_shutdown_function(function () {
    global $e107;
    chdir(__DIR__);
    include __DIR__ . '/e107_config.php';
    $site = $E107_CONFIG['site_path'];
    $e107->site_path = $site;
    foreach ($e107->e107_dirs as $name => $dir) {
        if (is_string($dir)) {
            $e107->e107_dirs[$name] = str_replace('[hash]', $site, $dir);
        }
    }
    define('USERNAME', {php:admin});
    define('USEREMAIL', {php:admin_email});
    $setup = new e_install();
    $setup->previous_steps = [
        'mysql' => ['server' => $mySQLserver, 'user' => $mySQLuser, 'password' => $mySQLpassword,
                    'db' => $mySQLdefaultdb, 'prefix' => $mySQLprefix],
        'language' => {php:lang},
        'admin' => ['display' => {php:admin}, 'user' => {php:admin}, 'password' => {php:admin_password},
                    'email' => {php:admin_email}],
        'generate_content' => 1,
        'install_plugins' => 1,
        'prefs' => ['sitename' => {php:title}, 'sitetheme' => DEFAULT_INSTALL_THEME],
    ];
    $e107->initInstallSql(compact('mySQLserver', 'mySQLuser', 'mySQLpassword', 'mySQLdefaultdb', 'mySQLprefix'));
    if ($error = $setup->create_tables()) {
        echo strip_tags($error);
        return;
    }
    $setup->import_configuration();
    if (!file_exists('.htaccess') && file_exists('e107.htaccess')) {
        rename('e107.htaccess', '.htaccess');
    }
});
$_GET = ['create_tables' => 1];
require __DIR__ . '/install.php';
