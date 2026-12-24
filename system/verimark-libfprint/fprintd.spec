# The source RPM carries both original signed Fedora inputs. Only the daemon
# is compiled. Never process the other already-built Fedora executables again.
%global debug_package %{nil}
%global __os_install_post %{nil}
# Generate RPM build ID links without re-running debugedit on Fedora clients.
%global __debug_package 1
%global __debug_install_post %{nil}
Name:           fprintd
Version:        1.94.5
Release:        6.fc45.jamesos.1
Summary:        Fedora fingerprint daemon with JamesOS disconnect cleanup
License:        GPL-2.0-or-later AND GFDL-1.1-or-later
URL:            https://gitlab.freedesktop.org/libfprint/fprintd
Vendor:         JamesOS
Packager:       JamesOS
ExclusiveArch:  x86_64
Source0:        fprintd-1.94.5-6.fc45.src.rpm
Source1:        fprintd-1.94.5-6.fc45.x86_64.rpm
Patch0:         fprintd-claim.patch
BuildRequires:  cpio gcc meson libfprint-devel polkit-devel systemd-devel gettext patch binutils
# The unmodified Fedora fprintd-pam requires this exact D-Bus provider.
Provides:       fprintd = 1.94.5-6.fc45

%description
Fedora 45 fprintd with asynchronous cleanup when a claimant disappears
during device open or close. All other files come from the matching
Fedora binary RPM. No replacement PAM module or scriptlets are shipped.

%prep
rpm2cpio %{SOURCE0} | cpio -idm
tar xf fprintd-v%{version}.tar.gz
cd fprintd-v%{version}
patch --fuzz=0 -p1 < %{PATCH0}

%build
cd fprintd-v%{version}
%meson -Dpam=false -Dman=false -Dsystemd_system_unit_dir=%{_unitdir}
%meson_build src/fprintd

%install
cd %{buildroot}
rpm2cpio %{SOURCE1} | cpio -idm
# rpmbuild regenerates the build ID links, including the new daemon ID.
rm -rf usr/lib/.build-id
cd -
install -m0755 fprintd-v%{version}/%{_vpath_builddir}/src/fprintd %{buildroot}%{_libexecdir}/fprintd
strip --strip-unneeded %{buildroot}%{_libexecdir}/fprintd
%find_lang %{name}

%files -f %{name}.lang
%dir %{_docdir}/fprintd
%doc %{_docdir}/fprintd/*
%{_bindir}/fprintd-*
%{_libexecdir}/fprintd
%{_sysconfdir}/fprintd.conf
%{_datadir}/dbus-1/system.d/net.reactivated.Fprint.conf
%{_datadir}/dbus-1/system-services/net.reactivated.Fprint.service
%{_unitdir}/fprintd.service
%{_datadir}/polkit-1/actions/net.reactivated.fprint.device.policy
%attr(0700, -, -) %{_localstatedir}/lib/fprint
%{_mandir}/man1/fprintd.1.gz

%changelog
* Sun Dec 13 2026 JamesOS - 1.94.5-6.fc45.jamesos.1
- Defer cleanup of vanished claimants inside open and close.
