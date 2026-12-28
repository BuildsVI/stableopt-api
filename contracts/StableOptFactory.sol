// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import "./StableOptVault.sol";

/**
 * @title StableOptFactory
 * @notice Factory contract that deploys new StableOpt vaults.
 *         Users call createVault() with their parameters from the UI wizard.
 */
contract StableOptFactory is Ownable {
    
    // Registry of all vaults
    address[] public allVaults;
    mapping(address => address[]) public userVaults;  // user => their vaults
    mapping(address => bool) public isVault;
    
    // Default engine address
    address public defaultEngine;
    
    // Approved assets (USDC, USDT, DAI, etc.)
    mapping(address => bool) public approvedAssets;
    
    event VaultCreated(
        address indexed vault,
        address indexed owner,
        address asset,
        string chain,
        uint256 maxExposure,
        uint256 buffer,
        uint256 minRisk
    );
    
    constructor(address _engine) Ownable(msg.sender) {
        require(_engine != address(0), "Invalid engine");
        defaultEngine = _engine;
    }
    
    /**
     * @notice Create a new yield optimization vault
     * @param _asset Stablecoin address (USDC, USDT, DAI)
     * @param _name Vault name (e.g., "StableOpt USDC Vault")
     * @param _symbol Vault share symbol (e.g., "soUSDC")
     * @param _maxExposureBps Max protocol exposure (2000-8000 bps)
     * @param _bufferBps Liquidity buffer (200-2000 bps)
     * @param _minRiskScore Minimum risk score (0-100)
     */
    function createVault(
        address _asset,
        string memory _name,
        string memory _symbol,
        uint256 _maxExposureBps,
        uint256 _bufferBps,
        uint256 _minRiskScore
    ) external returns (address vault) {
        require(approvedAssets[_asset], "Asset not approved");
        
        StableOptVault newVault = new StableOptVault(
            _asset,
            _name,
            _symbol,
            defaultEngine,
            _maxExposureBps,
            _bufferBps,
            _minRiskScore
        );
        
        // Transfer ownership to user
        newVault.transferOwnership(msg.sender);
        
        vault = address(newVault);
        allVaults.push(vault);
        userVaults[msg.sender].push(vault);
        isVault[vault] = true;
        
        emit VaultCreated(
            vault, msg.sender, _asset, "Base",
            _maxExposureBps, _bufferBps, _minRiskScore
        );
    }
    
    // ============================================
    // Admin
    // ============================================
    
    function approveAsset(address _asset) external onlyOwner {
        approvedAssets[_asset] = true;
    }
    
    function revokeAsset(address _asset) external onlyOwner {
        approvedAssets[_asset] = false;
    }
    
    function setDefaultEngine(address _engine) external onlyOwner {
        require(_engine != address(0), "Invalid engine");
        defaultEngine = _engine;
    }
    
    // ============================================
    // View
    // ============================================
    
    function getVaultCount() external view returns (uint256) {
        return allVaults.length;
    }
    
    function getUserVaults(address user) external view returns (address[] memory) {
        return userVaults[user];
    }
}
